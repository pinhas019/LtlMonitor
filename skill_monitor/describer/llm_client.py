"""The model that writes specs, behind one call: prompt in, JSON object out.

Which service, which model and where its key is are config. Raises `LlmUnavailable` when it
cannot be asked (no network, no key, a refused request), which is worth retrying; a bad
answer is a ValueError, which is not.
"""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from pathlib import Path

from skill_monitor.core.registry import Registry

LLM_CLIENTS = Registry("llm")


class LlmUnavailable(Exception):
    pass


class LlmClient(ABC):
    #: Part of a cached spec's identity: another model means another spec.
    model: str

    @abstractmethod
    def complete_json(self, prompt: str, schema: dict | None = None) -> dict:
        """`schema`: the JSON schema the answer must follow, for a service that can enforce one."""


@LLM_CLIENTS.register("openai_chat")
class OpenAiChatClient(LlmClient):
    """Any service that speaks the OpenAI chat-completions protocol: the cloud providers that
    offer it, or a local server (llama.cpp's llama-server). `url` is the base ending in the API version (.../v1).

    The key is read at every call, from a file (`api_key_file`) or an environment variable
    (`api_key_env`), so it is never in the config and can be added while this runs. `options`
    is merged into the request body as is (temperature, max_tokens, ...)."""

    INJECTED = ("opener",)

    def __init__(self, url: str, model: str, api_key_file: str | None = None,
                 api_key_env: str | None = None, timeout_s: float = 60.0,
                 options: dict | None = None, opener=urllib.request.urlopen):
        self.url, self.model, self.timeout_s = url.rstrip("/"), model, timeout_s
        self._key_file, self._key_env = api_key_file, api_key_env
        self._options, self._open = dict(options or {}), opener

    @staticmethod
    def config_problems(cfg) -> list[str]:
        out = []
        url = str(cfg["url"])
        if not url.startswith(("http://", "https://")):
            out.append(f"url: {cfg['url']!r} is not an http(s) address")
        elif url.startswith("http://") and (cfg.get("api_key_file") or cfg.get("api_key_env")):
            out.append("url: a key is never sent over plain http")
        if cfg.get("api_key_file") and cfg.get("api_key_env"):
            out.append("give api_key_file or api_key_env, not both")
        return out

    def _key(self) -> str | None:
        if self._key_file:
            try:
                key = Path(self._key_file).read_text(encoding="utf-8").strip()
            except OSError as exc:
                raise LlmUnavailable(f"no API key: {self._key_file}: {exc.strerror}") from exc
        elif self._key_env:
            key = os.environ.get(self._key_env, "").strip()
        else:
            return None
        if not key:
            raise LlmUnavailable(f"no API key in {self._key_file or '$' + self._key_env}")
        return key

    def complete_json(self, prompt: str, schema: dict | None = None) -> dict:
        shape = {"type": "json_schema", "json_schema": {"name": "answer", "strict": True, "schema": schema}}
        body = {"model": self.model, "messages": [{"role": "user", "content": prompt}],
                "response_format": shape if schema else {"type": "json_object"}, **self._options}
        headers = {"Content-Type": "application/json"}
        if key := self._key():
            headers["Authorization"] = f"Bearer {key}"
        request = urllib.request.Request(f"{self.url}/chat/completions", method="POST",
                                         data=json.dumps(body).encode(), headers=headers)
        try:
            with self._open(request, timeout=self.timeout_s) as response:
                reply = json.loads(response.read())
        except urllib.error.HTTPError as exc:
            detail = exc.read(300).decode("utf-8", "replace") if exc.fp else ""
            raise LlmUnavailable(f"{self.url}: HTTP {exc.code} {detail}".strip()) from exc
        except (OSError, ValueError) as exc:
            raise LlmUnavailable(f"{self.url}: {exc}") from exc
        try:
            text = reply["choices"][0]["message"]["content"].strip()
        except (KeyError, IndexError, TypeError, AttributeError) as exc:
            raise ValueError("the reply holds no message") from exc
        start, end = text.find("{"), text.rfind("}")      # some services add a code fence
        spec = json.loads(text[start:end + 1])
        if not isinstance(spec, dict):
            raise ValueError("the reply is not a JSON object")
        return spec

"""deploy/llm_entry.sh: a flat YAML file becomes llama-server's flags. The server is `echo`."""

import subprocess
from pathlib import Path

import pytest

ENTRY = Path(__file__).resolve().parents[1] / "deploy" / "llm_entry.sh"


def run(tmp_path, text):
    cfg = tmp_path / "llm.yaml"
    if text is not None:
        cfg.write_text(text, encoding="utf-8")
    return subprocess.run(["bash", str(ENTRY)], capture_output=True, text=True, encoding="utf-8",
                          env={"PATH": "/usr/bin:/bin", "LLM_CONFIG": str(cfg), "LLAMA_SERVER": "echo"})


def test_every_line_is_a_flag(tmp_path):
    done = run(tmp_path, "# a comment\n\nmodel: /data/m.gguf   # the file\nport: 8013\noffline: true\n"
                         "model-url: 'https://x.test/a#b'\nalias: \"two words\" # c")
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == ("--model /data/m.gguf --port 8013 --offline "
                                   "--model-url https://x.test/a#b --alias two words")


@pytest.mark.parametrize("text", [None, "model:\n  nested: 1\n", "- a\n", "Port 8013\n"])
def test_a_config_it_cannot_read_stops_it(tmp_path, text):
    done = run(tmp_path, text)
    assert done.returncode == 1 and "llm:" in done.stderr and done.stdout == ""

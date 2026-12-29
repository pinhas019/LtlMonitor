"""Pick an implementation by the `kind` a config names.

One registry per seam (where skills come from, where specs come from, which model writes
them). An implementation registers itself; nothing lists the kinds, so adding one is a new
class and a config line.
"""

from __future__ import annotations

import inspect


class Registry:
    def __init__(self, what: str):
        self.what = what
        self._kinds: dict[str, type] = {}

    def register(self, kind: str):
        def deco(cls):
            self._kinds[kind] = cls
            return cls
        return deco

    def kinds(self) -> list[str]:
        return sorted(self._kinds)

    def problems(self, cfg) -> list[str]:
        """What is wrong with `{kind: ..., <option>: ...}`; [] = `create` accepts it.
        A class lists the constructor arguments the program supplies in `INJECTED`; a
        config may not name those."""
        if not isinstance(cfg, dict):
            return [f"{self.what}: must be a mapping with a `kind`"]
        cls = self._kinds.get(cfg.get("kind"))
        if cls is None:
            return [f"{self.what}: kind {cfg.get('kind')!r} is not one of {self.kinds()}"]
        injected = getattr(cls, "INJECTED", ())
        params = {n: p for n, p in inspect.signature(cls).parameters.items() if n not in injected}
        label = f"{self.what} ({cfg['kind']})"
        out = [f"{label}: unknown key {k!r} (allowed: {sorted(params)})"
               for k in sorted(set(cfg) - {"kind"} - set(params))]
        out += [f"{label}: missing {n!r}" for n, p in params.items()
                if p.default is inspect.Parameter.empty and n not in cfg]
        check = getattr(cls, "config_problems", None)
        return out or ([f"{label}: {p}" for p in check(cfg)] if check else [])

    def create(self, cfg, **injected):
        found = self.problems(cfg)
        if found:
            raise ValueError("; ".join(found))
        cls = self._kinds[cfg["kind"]]
        accepted = getattr(cls, "INJECTED", ())
        return cls(**{k: v for k, v in cfg.items() if k != "kind"},
                   **{k: v for k, v in injected.items() if k in accepted})

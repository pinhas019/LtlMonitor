"""type name in a config -> class. The rest of the config is the constructor's arguments,
so an unknown key fails at start-up."""


class Registry(dict):
    def register(self, name):
        def add(cls):
            self[name] = cls
            return cls
        return add

    def build(self, cfg, **extra):
        cfg = dict(cfg)
        kind = cfg.pop("type")
        if kind not in self:
            raise KeyError(f"unknown type {kind!r}; known: {sorted(self)}")
        return self[kind](**cfg, **extra)

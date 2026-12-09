"""Write the navigator's config: the host-tuned pc config with the sim overlay on top.

path_manager's own overlay mechanism is one level (path_manager.yaml + cfdwa_tuning.yaml),
so the sim's layer is merged here into one file instead of editing either.

    nav_config.py <config/pc dir> <sim_overlay.yaml> <out.yaml>
"""
import sys

import yaml


def section(path):
    with open(path) as f:
        return (yaml.safe_load(f) or {}).get("path_manager", {}) or {}


def merged(pc_dir, overlay):
    base = section(f"{pc_dir}/path_manager.yaml")
    name = base.pop("overlay", None)
    if name:
        base.update(section(f"{pc_dir}/{name}"))
    base.update(section(overlay))
    return base


if __name__ == "__main__":
    pc_dir, overlay, out = sys.argv[1:4]
    with open(out, "w") as f:
        yaml.safe_dump({"path_manager": merged(pc_dir, overlay)}, f, sort_keys=False)

import sys

from skill_monitor import interface

if "--check" in sys.argv[1:]:
    bad = interface.stale()
    if bad:
        print(f"stale: {bad}; run python3 -m skill_monitor.interface", file=sys.stderr)
    sys.exit(1 if bad else 0)
for name, text in interface.render().items():
    (interface.HERE / name).write_text(text, encoding="utf-8")
    print(f"wrote {interface.HERE / name}")

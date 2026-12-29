"""run.sh and cluster/job.sh with stand-ins for apptainer and nvidia-smi. Nothing is built."""
import os
import subprocess

import pytest

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))

APPTAINER = r"""#!/bin/bash
echo "$*" >> "$CALLS"
if [ "$1" = build ]; then
    [ -z "${FAIL_BUILD:-}" ] || exit 1
    echo "image $RANDOM" > "${@: -2:1}"
fi
while [ $# -gt 0 ]; do
    if [ "$1" = --check ]; then
        printf '{\n  "ok": %s,\n  "sensors": {"a": {"ok": true}}\n}' "${SENSORS_OK:-true}" > "$2/result.json"
    fi
    shift
done
"""


@pytest.fixture
def host(tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for name, text in (("apptainer", APPTAINER), ("nvidia-smi", "#!/bin/bash\n")):
        (bin_dir / name).write_text(text)
        (bin_dir / name).chmod(0o755)
    root = tmp_path / "isaac"
    (root / "sif").mkdir(parents=True)
    (root / "sif" / "isaac-sim_6.0.1.sif").write_text("base")
    env = {"PATH": f"{bin_dir}:/usr/bin:/bin", "HOME": str(tmp_path), "USER": "me", "ISAAC_ROOT": str(root),
           "SCRATCH_ROOT": str(tmp_path / "scratch"), "CALLS": str(tmp_path / "calls"), "SLURM_SUBMIT_DIR": REPO}

    def run(script, *args, **extra):
        r = subprocess.run([os.path.join(HERE, script), *args], env={**env, **extra}, capture_output=True, text=True)
        calls = tmp_path / "calls"
        lines = calls.read_text().splitlines() if calls.exists() else []
        calls.unlink(missing_ok=True)
        return r, lines
    run.root = root
    run.scratch = tmp_path / "scratch"
    return run


def test_run_uses_the_checkout_or_the_code_in_the_image(host):
    r, (call,) = host("run.sh", "--set", "robot=g1")
    assert r.returncode == 0, r.stderr
    assert call.startswith("exec --nv") and "/sim:/opt/sim:ro" in call and call.endswith("--set robot=g1")
    image = host.root / "g1.sif"
    image.write_text("x")
    r, (call,) = host("run.sh", G1_SIF=str(image))
    assert call.startswith("run --nv") and "/opt/sim" not in call and call.endswith(str(image))
    assert "/isaac-sim/kit/cache" in call


def test_job_runs_every_step_in_order_and_cleans_up(host):
    r, calls = host("cluster/job.sh")
    assert r.returncode == 0, r.stderr
    assert [c.split()[0] for c in calls] == ["exec", "build", "run", "run"]
    assert "--check" in calls[2] and "--check" not in calls[3]
    assert (host.root / "sif/g1-isaac.sif").exists() and not list(host.scratch.iterdir())


def test_a_failed_check_stops_before_the_build(host):
    r, calls = host("cluster/job.sh", SENSORS_OK="false")
    assert r.returncode != 0 and len(calls) == 1 and "FAILED" in r.stderr


def test_rebuild_keeps_the_previous_image_and_a_failed_one_changes_nothing(host):
    image = host.root / "sif/g1-isaac.sif"
    image.write_text("old")
    r, _ = host("cluster/job.sh", "build", FAIL_BUILD="1")
    assert r.returncode != 0 and image.read_text() == "old" and not list(host.scratch.iterdir())
    r, _ = host("cluster/job.sh", "build")
    assert r.returncode == 0, r.stderr
    assert image.read_text() != "old" and (host.root / "sif/g1-isaac.sif.prev").read_text() == "old"


def test_a_mistyped_step_runs_nothing(host):
    r, calls = host("cluster/job.sh", "check", "biuld")
    assert r.returncode == 2 and not calls

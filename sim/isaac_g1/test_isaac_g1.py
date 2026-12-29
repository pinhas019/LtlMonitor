"""The parts stay separate, and the configs fit the code. No Isaac needed."""
import ast
import glob
import inspect
import math
import os
import re
import shutil
import sys

import pytest
import yaml

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))

from isaac_g1 import config  # noqa: E402
from isaac_g1.env import ENVS  # noqa: E402
from isaac_g1.geometry import MOUNT_TO_USD_CAMERA, quat_from_rpy, quat_mul  # noqa: E402
from isaac_g1.robot import ROBOTS  # noqa: E402
from isaac_g1.sensors import SENSORS  # noqa: E402

REGISTRY = {"robot": ROBOTS, "env": ENVS, "sensor": SENSORS}


def configs(kind):
    return sorted(glob.glob(os.path.join(HERE, "configs", kind, "*.yaml")))


@pytest.mark.parametrize("kind", REGISTRY)
def test_every_config_builds_its_part(kind):
    extra = {"name": "x"} if kind == "sensor" else {}
    assert configs(kind)
    for path in configs(kind):
        with open(path, encoding="utf-8") as f:
            REGISTRY[kind].build(yaml.safe_load(f), **extra)


@pytest.fixture
def root(tmp_path):
    shutil.copytree(config.CONFIGS, tmp_path / "configs")
    other = yaml.safe_load((tmp_path / "configs/robot/g1.yaml").read_text())
    other.update(usd="/models/other.usd", base_link="base")
    for m in other["mounts"].values():
        m.update(link="skull", pos=[0, 0, 1])
        m.pop("measured_in", None)
    (tmp_path / "configs/robot/other.yaml").write_text(yaml.safe_dump(other))
    return str(tmp_path / "configs")


def test_swapping_the_robot_leaves_every_other_part_alone(root):
    a, b = config.load(root=root), config.load(root=root, overrides=["robot=other"])
    assert a.pop("robot") != b.pop("robot")
    assert a == b


def test_parts_do_not_import_each_other():
    allowed = {"registry", "geometry", "base", "sensors", ""}
    for path in [os.path.join(HERE, f) for f in ("robot.py", "env.py", "stream.py", "config.py")] \
            + glob.glob(os.path.join(HERE, "sensors", "*.py")):
        for node in ast.walk(ast.parse(open(path, encoding="utf-8").read())):
            if isinstance(node, ast.ImportFrom) and node.level:
                assert (node.module or "") in allowed, f"{path} imports {node.module}"


def test_sensors_name_no_robot_link():
    links = {m["link"] for p in configs("robot") for m in yaml.safe_load(open(p))["mounts"].values()}
    for path in configs("sensor") + glob.glob(os.path.join(HERE, "sensors", "*.py")):
        assert not [x for x in links if x in open(path, encoding="utf-8").read()], path


def test_no_host_specific_path_or_address_in_code():
    for path in glob.glob(os.path.join(HERE, "**", "*"), recursive=True):
        if os.sep + "cluster" + os.sep in path:  # the one place for cluster defaults
            continue
        if path.endswith((".py", ".sh", ".def", ".yaml")) and path != os.path.abspath(__file__):
            text = open(path, encoding="utf-8").read()
            assert not re.search(r"/home/\w|/scratch|132\.7\d\.", text), path


def test_a_missing_mount_and_a_mistyped_setting_fail_early(root):
    with pytest.raises(ValueError, match="gone"):
        config.load(root=root, overrides=["sensors.mid360.mount=gone"])
    with pytest.raises(KeyError):
        config.load(root=root, overrides=["stream.signl_port=1"])
    with pytest.raises(FileNotFoundError, match="g1"):
        config.load(root=root, overrides=["robot=nope"])


def test_lidar_arrays_have_one_entry_per_beam():
    lidar = SENSORS.build(config.load(overrides=["sensors.mid360.beams=8"])["sensors"]["mid360"], name="l")
    assert {len(v) for k, v in lidar.attributes().items() if "emitterState" in k} == {8}


def rotate(q, v):
    w, x, y, z = q
    return quat_mul(quat_mul(q, (0, *v)), (w, -x, -y, -z))[1:]


def test_camera_looks_along_the_mounts_x_with_z_up():
    assert rotate(MOUNT_TO_USD_CAMERA, (0, 0, -1)) == pytest.approx((1, 0, 0))
    assert rotate(MOUNT_TO_USD_CAMERA, (0, 1, 0)) == pytest.approx((0, 0, 1))
    pitch = math.radians(30)  # pitched down
    q = quat_mul(quat_from_rpy((0, 30, 0)), MOUNT_TO_USD_CAMERA)
    assert rotate(q, (0, 0, -1)) == pytest.approx((math.cos(pitch), 0, -math.sin(pitch)))


def test_g1_mounts_equal_the_mujoco_sims():
    tree = ast.parse(open(os.path.join(HERE, "..", "mujoco_g1", "make_scene.py"), encoding="utf-8").read())
    mj = {n.targets[0].id: {k.arg: ast.literal_eval(k.value) for k in n.value.keywords}
          for n in tree.body if isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") in ("MID360", "CAMERA")}
    mounts = config.load()["robot"]["mounts"]
    for theirs, ours in (("CAMERA", "head_camera"), ("MID360", "head_lidar")):
        m = mounts[ours]
        assert m.get("measured_in", m["link"]) == mj[theirs]["body"]
        assert tuple(m["pos"]) == mj[theirs]["pos"] and tuple(m["rpy_deg"]) == mj[theirs]["rpy_deg"]

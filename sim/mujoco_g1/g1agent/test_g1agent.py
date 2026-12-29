"""sim_agent's swaps and seed_local's files. Mocked: no agent, no openssl, no robot."""
import os
import sys

import pytest
import yaml

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import seed_local as S  # noqa: E402
import sim_agent as A  # noqa: E402

CFG = {"hosts": {"thor": {"links": {"cable": {"addr": "192.168.123.100", "iface": "end0"},
                                    "lab": {"addr": "192.168.0.137", "iface": "wlx"}}},
                 "g1": {"links": {"cable": {"addr": "192.168.123.164", "iface": "eth0"},
                                  "g1net": {"addr": "192.168.50.100", "iface": "wlan0"}}}}}


def test_every_link_of_every_host_is_loopback():
    for side in (S.robot_yaml(CFG, "t" * 32), S.pc_yaml(CFG, "t" * 32, "pin")):
        links = [l for h in side["hosts"].values() for l in h["links"].values()]
        assert len(links) == 4 and all(l == {"addr": "127.0.0.1", "iface": "lo"} for l in links)


class Spec:
    def __init__(self, cmd, pre):
        self.cmd, self.pre = cmd, pre


def test_bridge_is_the_t265_model_and_absent_hardware_fails():
    specs = A.sim_specs({"loco": "LIVE", "watchdog": "LIVE", "bridge": "X", "lidar": "X", "arm": "LIVE",
                         "slam": "X"}, Spec)
    assert "mid360.py" in specs["lidar"].cmd("cable", False)
    assert specs["loco"] == "LIVE" and specs["watchdog"] == "LIVE"
    assert "t265_odom.py" in specs["bridge"].cmd("cable", False)
    assert specs["arm"] == "LIVE"                      # the release's arm_server: the sim answers it
    assert "exit 1" in specs["slam"].cmd("cable", False)


class ApiError(Exception):
    def __init__(self, code, msg):
        super().__init__(msg)
        self.code = code


def test_routes_refuse_what_the_sim_lacks_and_keep_the_rest():
    ok = lambda b, q: "ok"  # noqa: E731
    r = A.sim_routes({("POST", "/v1/rf/band"): ok, ("GET", "/v1/rf/status"): ok,
                      ("POST", "/v1/clock"): ok, ("POST", "/v1/robot/fsm"): ok}, ApiError)
    assert r[("GET", "/v1/rf/status")]({}, {}) == "ok"
    assert r[("POST", "/v1/robot/fsm")]({}, {}) == "ok"
    for key in (("POST", "/v1/rf/band"), ("POST", "/v1/clock")):
        with pytest.raises(ApiError) as e:
            r[key]({}, {})
        assert e.value.code == 409


def test_seeding_writes_once_and_pins_the_cert(tmp_path, monkeypatch):
    cdir = tmp_path / "config"
    (cdir / "pc").mkdir(parents=True)
    (cdir / "system.yaml").write_text(yaml.safe_dump(CFG), encoding="utf-8")
    (cdir / "pc" / "path_manager.yaml").write_text(yaml.safe_dump({"path_manager": {"planner": "cf_dwa_move", "x": 1}}), encoding="utf-8")
    ov = tmp_path / "ov.yaml"
    (cdir / "pc" / "pick_place.yaml").write_text(yaml.safe_dump({"pick_place": {"camera": "none", "hand_model": "inspire"}}), encoding="utf-8")
    ov.write_text(yaml.safe_dump({"path_manager": {"planner": "astar"}, "pick_place": {"camera": "g1_head"}}), encoding="utf-8")

    def fake_openssl(argv, **kw):
        crt = argv[argv.index("-out") + 1]
        os.makedirs(os.path.dirname(crt), exist_ok=True)
        open(crt, "w", encoding="utf-8").write("CRT")
        open(argv[argv.index("-keyout") + 1], "w", encoding="utf-8").write("KEY")
    monkeypatch.setattr(S, "cert_pin", lambda crt: "ab" * 32)
    monkeypatch.setattr(S, "path_getter", lambda cdir: {"container.trav.repo": "/workspaces/TRAV"}.get)
    (cdir / "pc" / "gridmap_traversability.yaml").write_text("b: \"@{container.trav.repo}/x.py\"  # keep\n", encoding="utf-8")
    S.main(str(cdir), str(ov), str(tmp_path / "robot"), str(tmp_path / "pc"), run=fake_openssl)
    pc = yaml.safe_load((tmp_path / "pc" / "local.yaml").read_text(encoding="utf-8"))
    rb = yaml.safe_load((tmp_path / "robot" / "local.yaml").read_text(encoding="utf-8"))
    assert pc["pc"]["agent"]["token"] == rb["robot"]["agent"]["token"] and pc["pc"]["agent"]["cert_sha256"] == "ab" * 32
    pm = yaml.safe_load((tmp_path / "pc" / "path_manager.yaml").read_text(encoding="utf-8"))["path_manager"]
    assert pm == {"planner": "astar", "x": 1}
    pp = yaml.safe_load((tmp_path / "pc" / "pick_place.yaml").read_text(encoding="utf-8"))["pick_place"]
    assert pp == {"camera": "g1_head", "hand_model": "inspire"}      # the pick sees; the rest is the release's
    assert (tmp_path / "pc" / "gridmap_traversability.yaml").read_text(encoding="utf-8") == 'b: "/workspaces/TRAV/x.py"  # keep\n'
    assert pc["hosts"] == rb["hosts"]   # same block: the config push's digest matches
    (tmp_path / "pc" / "path_manager.yaml").write_text("tuned", encoding="utf-8")   # the host's tuning wins
    S.main(str(cdir), str(ov), str(tmp_path / "robot"), str(tmp_path / "pc"), run=fake_openssl)
    assert (tmp_path / "pc" / "path_manager.yaml").read_text(encoding="utf-8") == "tuned"


def test_no_lab_address_left_in_either_side():
    import re
    for side in (S.robot_yaml(CFG, "t" * 32), S.pc_yaml(CFG, "t" * 32, "pin")):
        ips = re.findall(r"\d+\.\d+\.\d+\.\d+", yaml.safe_dump(side))
        assert ips and all(ip.startswith("127.") for ip in ips)
    rb, pc = S.robot_yaml(CFG, "t" * 32), S.pc_yaml(CFG, "t" * 32, "pin")
    assert {k: rb[k] for k in S.LOOPBACK_SYSTEM} == {k: pc[k] for k in S.LOOPBACK_SYSTEM}

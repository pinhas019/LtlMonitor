"""docker_sim against the live rows' exact docker command shapes (pc 1.0.27 run_*.sh,
g1_console.py _orch_cmd). Mocked: no process is started."""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import docker_sim as D  # noqa: E402

REL = ["-v", "/workspaces/TRAV:/workspaces/TRAV:ro", "-v", "/workspaces/TRAV/local:/workspaces/TRAV/local",
       "-e", "CONFIG_DIR=/awesome-humanoid/config"]


@pytest.fixture(autouse=True)
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(D, "STATE", str(tmp_path))
    monkeypatch.chdir(tmp_path)


class Exec:
    def __init__(self):
        self.calls = []

    def __call__(self, file, argv, env):
        self.calls.append((file, argv, env))


def test_control_row_runs_its_payload_with_the_sim_graph():
    ex = Exec()
    argv = ["-i", "--rm", "--name", "trav_control", "--network", "host", *REL,
            "-e", "RMW_IMPLEMENTATION=rmw_cyclonedds_cpp", "-e", "CYCLONEDDS_URI=/x.xml",
            "trav:latest", "python3", "/workspaces/TRAV/src/main/control_layer.py",
            "--ros-args", "-p", "net:=udp"]
    assert D.cmd_run(argv, {"PWD": os.getcwd(), "ROS_DOMAIN_ID": "42"}, execvpe=ex,
                     chdir=lambda d: None) == 0
    file, payload, env = ex.calls[0]
    assert payload[1].endswith("control_layer.py") and file == "python3"
    assert "RMW_IMPLEMENTATION" not in env and "CYCLONEDDS_URI" not in env
    assert env["ROS_DOMAIN_ID"] == "42" and env["CONFIG_DIR"] == "/awesome-humanoid/config"
    assert D.load("trav_control")["pid"] == os.getpid()


def test_app_container_is_detached_and_exec_runs_in_it():
    started = []

    class P:
        pid = os.getpid()  # alive for the check

    def popen(payload, **kw):
        started.append((payload, kw))
        return P()

    argv = ["-d", "--name", "trav_app", "--privileged", "--network=host", "--group-add", "video",
            "-e", "DISPLAY=:1", "-v", "/tmp/.X11-unix:/tmp/.X11-unix", "-w", "/workspaces/TRAV", *REL,
            "trav:latest", "sleep", "infinity"]
    assert D.cmd_run(argv, {}, popen=popen) == 0
    assert started[0][0] == ["sleep", "infinity"] and started[0][1]["start_new_session"]
    ex = Exec()
    rc = D.cmd_exec(["trav_app", "bash", "-lc", "exec python3 maps/metric_map_app.py"],
                    {"DISPLAY": ":0"}, execvpe=ex, chdir=lambda d: None)
    assert rc == 0 and ex.calls[0][1][-1].endswith("metric_map_app.py")
    assert ex.calls[0][2]["DISPLAY"] == ":0"


def test_exec_into_a_missing_container_fails():
    assert D.cmd_exec(["trav_app", "true"], {}, execvpe=Exec()) == 1


def test_orchestrator_aimed_at_the_real_g1_is_refused():
    with pytest.raises(D.Refused):
        D.cmd_run(["--rm", "--name", "trav_orch", "--network", "host", "trav:pick", "bash", "-lc",
                   "exec python3 src/main/orchestrator.py --host 0.0.0.0 --arm-host 192.168.123.164"],
                  {}, execvpe=Exec())


def test_loopback_and_unspecified_addresses_pass():
    D.check_addresses(["--host 0.0.0.0 --arm-host 127.0.0.1", "v1.0.27"])


def test_missing_images_fail_like_docker():
    assert D.cmd_run(["--rm", "trav:curobo", "true"], {}, execvpe=Exec()) == 125
    assert D.main(["image", "inspect", "trav:curobo"]) == 1
    assert D.main(["image", "inspect", "trav:agx"]) == 0


def test_head_compose_and_unknown_verbs_fail_loudly():
    assert D.main(["compose", "-f", "docker/head-nav/compose.yaml", "up", "-d", "head"]) == 1
    assert D.main(["start", "trav_head"]) == 1
    assert D.main(["pull", "trav:latest"]) == 2
    assert D.main(["run", "--mystery", "trav:latest", "true"]) == 126


def test_inspect_running_and_rm():
    D.save("trav_x", {"pid": os.getpid(), "pgid": os.getpgid(0), "env": {}, "cwd": "/"})
    assert D.alive(D.load("trav_x"))
    D.save("trav_y", {"pid": 2 ** 22 + 7, "pgid": 2 ** 22 + 7, "env": {}, "cwd": "/"})
    assert D.main(["rm", "-f", "trav_y"]) == 0 and D.load("trav_y") is None
    assert D.main(["inspect", "-f", "{{.State.Running}}", "trav_nope"]) == 1

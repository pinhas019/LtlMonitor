"""The integration contract (skill_monitor/interface/*.yaml) and the host's config
(skill_monitor/host_config.py): the files match the code, and a host config is strict."""
import copy

import pytest
import yaml

from skill_monitor import host_config, interface
from skill_monitor.core import adapter_spec

GOOD = {
    "interface": host_config.INTERFACE,
    "adapter": "real_g1",
    "spec": "formulas_g1.json",
    "tick_hz": 2.0,
    "inputs": {
        "odom": {"topic": "/robot/odom"},
        "points": {"topic": "/robot/points", "qos": "sensor_data"},
        "status": {"topic": "/robot/nav_status", "qos": 5},
    },
}


def with_(**changes):
    doc = copy.deepcopy(GOOD)
    doc.update(changes)
    return doc


def test_the_contract_files_are_generated_from_the_current_code():
    assert interface.stale() == [], "run: python3 -m skill_monitor.interface"


def test_the_contract_names_the_version_and_every_required_slot():
    inputs = yaml.safe_load((interface.HERE / "inputs.yaml").read_text(encoding="utf-8"))
    assert inputs["version"] == interface.version()
    assert inputs["interface"] == host_config.INTERFACE
    assert inputs["profiles"]["real_g1"]["unbound_required"] == ["odom", "points", "status"]
    # what a host must publish on the JSON status slot, not just "a String"
    assert "mode" in inputs["profiles"]["real_g1"]["slots"]["status"]["reads"]


def test_a_complete_host_config_parses_with_its_defaults():
    cfg = host_config.parse(GOOD)
    assert (cfg["adapter"], cfg["spec"], cfg["tick_hz"]) == ("real_g1", "formulas_g1.json", 2.0)
    doc = copy.deepcopy(GOOD)
    del doc["tick_hz"]
    assert host_config.parse(doc)["tick_hz"] == 1.0


def test_bound_topics_reach_the_sources_and_the_descriptor_is_not_mutated():
    spec = adapter_spec.load("real_g1", bindings=GOOD["inputs"])
    by_id = {s.id: s for s in spec.sources}
    assert by_id["points"].topic == "/robot/points" and by_id["points"].qos == "sensor_data"
    assert by_id["goal"].topic is None                     # optional, left unbound
    assert adapter_spec.unbound_required(spec) == []
    assert adapter_spec.unbound_required(adapter_spec.load("real_g1")) == ["odom", "points", "status"]


@pytest.mark.parametrize("doc, needle", [
    (with_(interface=99), "interface"),
    (with_(extra=1), "unknown key 'extra'"),
    (with_(adapter="nope"), "adapter"),
    (with_(spec="no_such_spec.json"), "spec"),
    (with_(tick_hz=0), "tick_hz"),
    (with_(inputs={"odom": {"topic": "/o"}}), "required slot(s) ['points', 'status']"),
    (with_(inputs={**GOOD["inputs"], "lidar": {"topic": "/l"}}), "unknown input slot"),
    (with_(inputs={**GOOD["inputs"], "odom": "/o"}), "a binding is"),
    (with_(inputs={**GOOD["inputs"], "odom": {"topic": "o"}}), "a binding is"),
    (with_(inputs={**GOOD["inputs"], "odom": {"topic": "/o", "qos": "fast"}}), "qos"),
    (["not", "a", "mapping"], "mapping"),
])
def test_a_wrong_host_config_is_refused_with_the_reason(doc, needle):
    found = host_config.problems(doc)
    assert any(needle in p for p in found), found
    with pytest.raises(ValueError):
        host_config.parse(doc)


def test_the_cli_prints_the_run_arguments_and_fails_on_a_bad_file(tmp_path, capsys):
    good = tmp_path / "host.yaml"
    good.write_text(yaml.safe_dump(GOOD), encoding="utf-8")
    assert host_config.main(["args", str(good)]) == 0
    assert capsys.readouterr().out.split() == ["real_g1", "formulas_g1.json", "2.0", "-"]
    bad = tmp_path / "bad.yaml"
    bad.write_text(yaml.safe_dump(with_(inputs={})), encoding="utf-8")
    assert host_config.main(["check", str(bad)]) == 1
    assert "not bound" in capsys.readouterr().err
    assert host_config.main(["check"]) == 2

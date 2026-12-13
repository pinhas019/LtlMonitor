"""LocoState with a fake clock: no DDS, no sim."""
import json

import pytest

from loco_service import ERR_PARAM, ZERO, LocoState, serve


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def vel(vx, vy, wz, duration=1.0):
    return json.dumps({"velocity": [vx, vy, wz], "duration": duration})


def test_velocity_expires_after_duration():
    c = Clock(); s = LocoState(clock=c)
    assert s.velocity() == ZERO
    assert s.on_set_velocity(vel(0.5, 0.0, 0.2)) == (0, "")
    c.t += 0.99
    assert s.velocity() == (0.5, 0.0, 0.2)
    c.t += 0.02
    assert s.velocity() == ZERO  # Move()'s 1 s dead-man


def test_bad_payload_rejected_and_keeps_last():
    c = Clock(); s = LocoState(clock=c)
    s.on_set_velocity(vel(0.3, 0, 0))
    for bad in ("not json", "{}", json.dumps({"velocity": [1, 2]}), vel(1, 0, 0, -1)):
        assert s.on_set_velocity(bad)[0] == ERR_PARAM
    assert s.velocity() == (0.3, 0.0, 0.0)


def test_fsm_roundtrip():
    s = LocoState()
    assert s.on_set_fsm_id(json.dumps({"data": 500})) == (0, "")
    assert json.loads(s.on_get_fsm_id("")[1]) == {"data": 500}
    assert s.on_set_fsm_id("{}")[0] == ERR_PARAM


@pytest.mark.parametrize("domain,iface", [(0, "eth0"), (1, "eth0"), (0, "wlan0")])
def test_refuses_real_robot_network(domain, iface):
    with pytest.raises(SystemExit):
        serve(LocoState(), domain, iface)

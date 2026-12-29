"""LocoState with a fake clock: no DDS, no sim.

`client` is the SDK's own LocoClient with its DDS stub replaced by a direct call into
LocoState's handlers, so each request is the exact JSON the robot code sends."""
import json

import pytest

from loco_service import ERR_FSM_STATE, ERR_PARAM, ZERO, LocoState, serve


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def vel(vx, vy, wz, duration=1.0):
    return json.dumps({"velocity": [vx, vy, wz], "duration": duration})


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def state(clock):
    return LocoState(clock=clock)


@pytest.fixture
def client(state, monkeypatch):
    """SDK LocoClient -> rpc.Server's dispatch -> LocoState; no ClientStub, no DDS."""
    LocoClient = pytest.importorskip("unitree_sdk2py.g1.loco.g1_loco_client").LocoClient
    from unitree_sdk2py.rpc import client_base
    monkeypatch.setattr(client_base.ClientBase, "__init__", lambda self, name: None)
    handlers = state.handlers()

    def call_base(api_id, parameter, *_):
        if api_id not in handlers:
            return 3203, ""                      # RPC_ERR_SERVER_API_NOT_IMPL
        code, data = handlers[api_id](parameter)
        return code, (data if code == 0 else "")  # as rpc.Server blanks data on error

    c = LocoClient()
    c.Init()
    c._CallBase = call_base
    return c


def read(client, api_id):
    code, data = client._Call(api_id, "{}")       # g1_mode.read_state's request
    return code, (json.loads(data)["data"] if code == 0 else None)


# ---- dead-man (unchanged behaviour) ----------------------------------------------------
def test_velocity_expires_after_duration(clock, state):
    assert state.velocity() == ZERO
    assert state.on_set_velocity(vel(0.5, 0.0, 0.2)) == (0, "")
    clock.t += 0.99
    assert state.velocity() == (0.5, 0.0, 0.2)
    clock.t += 0.02
    assert state.velocity() == ZERO  # Move()'s 1 s dead-man


def test_bad_payload_rejected_and_keeps_last(state):
    state.on_set_velocity(vel(0.3, 0, 0))
    for bad in ("not json", "{}", json.dumps({"velocity": [1, 2]}), vel(1, 0, 0, -1)):
        assert state.on_set_velocity(bad)[0] == ERR_PARAM
    assert state.velocity() == (0.3, 0.0, 0.0)


def test_move_through_the_sdk_client(clock, state, client):
    client.Move(0.4, 0.1, -0.2)                   # robot_link.UnitreeLocoLink.send_velocity
    assert state.velocity() == (0.4, 0.1, -0.2)
    clock.t += 1.01
    assert state.velocity() == ZERO
    client.Move(0.4, 0, 0, continous_move=True)   # 864000 s
    client.StopMove()
    assert state.velocity() == ZERO


# ---- every served api id round-trips its JSON ------------------------------------------
def test_serves_every_id_the_robot_code_calls(state):
    used = {7001, 7002, 7003, 7004, 7005, 7101, 7105, 7107}   # g1_mode, robot_link, ops
    sdk_sets = {7102, 7103, 7104}                              # LocoClient methods, same {"data"} form
    assert used | sdk_sets == set(state.handlers())


def test_status_reads_like_a_standing_robot(client):
    """g1_mode.py --status: READ_APIS 7001..7005 with "{}", each answering {"data": x}."""
    got = {api: read(client, api) for api in (7001, 7002, 7003, 7004, 7005)}
    assert got[7001] == (0, 500)
    assert all(code == 0 and isinstance(v, (int, float)) for code, v in got.values())


@pytest.mark.parametrize("parameter", ["{}", ""])  # g1_mode sends "{}", g1_loco_query ''
def test_getters_ignore_the_parameter(state, parameter):
    assert json.loads(state.handlers()[7001](parameter)[1]) == {"data": 500}


@pytest.mark.parametrize("mode,fsm", [("normal", 500), ("run", 801), ("lock", 4),
                                      ("damp", 1), ("zero", 0)])
def test_g1_mode_modes(client, mode, fsm):
    """g1_mode.MODES: SetFsmId(500/801/4), Damp(), ZeroTorque() -> read back by 7001."""
    calls = {"normal": lambda: client.SetFsmId(500), "run": lambda: client.SetFsmId(801),
             "lock": lambda: client.SetFsmId(4), "damp": client.Damp, "zero": client.ZeroTorque}
    calls[mode]()
    assert read(client, 7001) == (0, fsm)


def test_speed_mode_needs_registration_then_sticks(state, client):
    """g1_mode.set_speed_mode: _RegistApi(7107) first, then {"data": n}."""
    assert client._Call(7107, json.dumps({"data": 3}))[0] == 3103   # not registered: never sent
    client._RegistApi(7107, 0)
    for n in range(4):
        assert client._Call(7107, json.dumps({"data": n})) == (0, "")
        assert state.speed_mode == n
    for bad in ({"data": 4}, {"data": -1}, {"data": True}, {}):
        assert client._Call(7107, json.dumps(bad))[0] == ERR_PARAM
    assert state.speed_mode == 3


def test_gait_setters_refused_in_normal_and_run(client):
    """g1_mode.py: SetBalanceMode/SetSwingHeight/SetStandHeight answer 7301 in 500/801."""
    for fsm in (500, 801):
        client.SetFsmId(fsm)
        assert client.SetBalanceMode(1) == ERR_FSM_STATE
        assert client._Call(7103, json.dumps({"data": 0.1}))[0] == ERR_FSM_STATE
        assert client.SetStandHeight(0.7) == ERR_FSM_STATE
    assert read(client, 7003) == (0, 0)


def test_gait_setters_round_trip_outside_walking(client):
    client.StandUp()                                  # FSM 4
    assert client.SetBalanceMode(1) == 0 and read(client, 7003) == (0, 1)
    assert client._Call(7103, json.dumps({"data": 0.12}))[0] == 0
    assert read(client, 7004) == (0, 0.12)
    assert client.SetStandHeight(0.7) == 0 and read(client, 7005) == (0, 0.7)
    assert client.SetBalanceMode("x") == ERR_PARAM


def test_unserved_ids_answer_not_impl(client):
    assert client._Call(7006, "{}")[0] == 3203        # GetPhase, deprecated
    assert client.SetTaskId(1) == 3203                # arm task


def test_bad_fsm_payload(state):
    assert state.on_set_fsm_id("{}")[0] == ERR_PARAM
    assert state.on_set_fsm_id(json.dumps({"data": "x"}))[0] == ERR_PARAM
    assert state.fsm_id == 500


# ---- FSM transitions ------------------------------------------------------------------
@pytest.mark.parametrize("fsm,posture", [(500, "walk"), (801, "walk"), (802, "walk"),
                                         (4, "lock"), (1, "damp"), (0, "zero"), (3, "lock")])
def test_posture(state, fsm, posture):
    state.on_set_fsm_id(json.dumps({"data": fsm}))
    assert state.posture() == posture


@pytest.mark.parametrize("fsm", [0, 1, 4])
def test_no_velocity_outside_walking(state, client, fsm):
    client.SetFsmId(fsm)
    client.Move(0.5, 0, 0)                            # accepted; Move discards the code anyway
    assert state.velocity() == ZERO


@pytest.mark.parametrize("stop", [0, 1, 4])
def test_stop_clears_a_continuous_move(state, client, stop):
    """Damp/lock mid-walk must not resume the old command on return to normal."""
    client.Move(0.5, 0, 0, continous_move=True)
    client.SetFsmId(stop)
    client.SetFsmId(500)
    assert state.velocity() == ZERO


def test_normal_to_run_keeps_the_command(state, client):
    client.Move(0.5, 0, 0)
    client.SetFsmId(801)
    assert state.velocity() == (0.5, 0.0, 0.0)


def test_recover_from_damp(state, client):
    client.Damp()
    client.SetFsmId(500)
    client.Move(0.3, 0, 0)
    assert state.posture() == "walk" and state.velocity() == (0.3, 0.0, 0.0)


# ---- the DDS shell ----------------------------------------------------------------------
@pytest.mark.parametrize("domain,iface", [(0, "eth0"), (1, "eth0"), (0, "wlan0")])
def test_refuses_real_robot_network(domain, iface):
    with pytest.raises(SystemExit):
        serve(LocoState(), domain, iface)


def test_serve_registers_every_handler(monkeypatch):
    """serve() on lo with the SDK's channel/server replaced: every handler registered."""
    pytest.importorskip("unitree_sdk2py")
    import unitree_sdk2py.core.channel as channel
    import unitree_sdk2py.rpc.server as server
    got = {}

    class FakeServer:
        def __init__(self, name): got["name"] = name
        def _SetApiVersion(self, v): got["version"] = v
        def _RegistHandler(self, api, h, lease): got.setdefault("apis", set()).add(api)
        def Init(self): pass
        def Start(self, prio): got["started"] = True

    monkeypatch.setattr(channel, "ChannelFactoryInitialize", lambda d, i: got.update(dds=(d, i)))
    monkeypatch.setattr(server, "Server", FakeServer)
    s = LocoState()
    serve(s, 0, "lo")
    assert got == {"dds": (0, "lo"), "name": "loco", "version": "1.0.0.0",
                   "apis": set(s.handlers()), "started": True}

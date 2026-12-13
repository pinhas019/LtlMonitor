"""The G1 `loco` RPC service, answered by the sim instead of the robot.

The robot stack's LocoClient (unitree_sdk2py) sends JSON requests on DDS
service "loco"; this registers the same api ids so the stack runs unchanged
against MuJoCo. LocoState is pure (injected clock); SimLocoServer is the DDS shell.

Implemented: 7001 GetFsmId, 7101 SetFsmId, 7105 SetVelocity. Anything else
answers RPC_ERR_SERVER_API_NOT_IMPL, as the SDK does for unknown ids.
ponytail: velocity is accepted in any FSM state (the real robot needs a
stand/walk FSM first); gate it on fsm_id if a test needs that behaviour.
"""
import json
import threading
import time

API_GET_FSM_ID, API_SET_FSM_ID, API_SET_VELOCITY = 7001, 7101, 7105
ERR_PARAM = 3001  # ponytail: any non-zero code; the stack only checks != 0
ZERO = (0.0, 0.0, 0.0)


class LocoState:
    """Velocity command with the SDK's `duration` dead-man, plus the FSM id."""

    def __init__(self, clock=time.monotonic, fsm_id=0):
        self._clock = clock
        self._lock = threading.Lock()
        self._vel, self._until = ZERO, 0.0
        self.fsm_id = fsm_id

    def velocity(self):
        with self._lock:
            return self._vel if self._clock() < self._until else ZERO

    # Handlers: parameter JSON string -> (code, data JSON string), as rpc.Server calls them.
    def on_set_velocity(self, parameter):
        try:
            p = json.loads(parameter)
            vel = tuple(float(v) for v in p["velocity"])
            duration = float(p.get("duration", 1.0))
            if len(vel) != 3 or duration < 0:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return ERR_PARAM, ""
        with self._lock:
            if vel != self._vel:  # log changes only: the pc resends at ~10 Hz
                print(f"[loco] velocity {vel} for {duration:.2f} s", flush=True)
            self._vel, self._until = vel, self._clock() + duration
        return 0, ""

    def on_set_fsm_id(self, parameter):
        try:
            self.fsm_id = int(json.loads(parameter)["data"])
            print(f"[loco] fsm_id {self.fsm_id}", flush=True)
        except (ValueError, KeyError, TypeError):
            return ERR_PARAM, ""
        return 0, ""

    def on_get_fsm_id(self, _parameter):
        return 0, json.dumps({"data": self.fsm_id})


def serve(state, domain, iface="lo"):
    """Register `state` as DDS service "loco", on loopback only. Domain 0 is the robot's
    (console mode: the live loco_server.py and g1_mode.py use it); on lo it cannot reach
    a real G1, which is only ever on a LAN interface."""
    if iface != "lo":
        raise SystemExit(f"refusing domain={domain} iface={iface}: the sim serves only on lo, "
                         "never next to a real G1")
    from unitree_sdk2py.core.channel import ChannelFactoryInitialize
    from unitree_sdk2py.g1.loco.g1_loco_api import LOCO_API_VERSION, LOCO_SERVICE_NAME
    from unitree_sdk2py.rpc.server import Server

    ChannelFactoryInitialize(domain, iface)
    srv = Server(LOCO_SERVICE_NAME)
    srv._SetApiVersion(LOCO_API_VERSION)
    srv._RegistHandler(API_GET_FSM_ID, state.on_get_fsm_id, False)
    srv._RegistHandler(API_SET_FSM_ID, state.on_set_fsm_id, False)
    srv._RegistHandler(API_SET_VELOCITY, state.on_set_velocity, False)
    srv.Init()
    srv.Start(False)
    return srv

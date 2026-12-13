"""The G1 `loco` RPC service, answered by the sim instead of the robot.

The robot stack's LocoClient (unitree_sdk2py) sends JSON requests on DDS
service "loco"; this registers the same api ids so the stack runs unchanged
against MuJoCo. LocoState is pure (injected clock); serve() is the DDS shell.

Served (every id the live robot code calls; see docs/system.md, "Not exercised"):
  GET  7001 fsm_id, 7002 fsm_mode, 7003 balance_mode, 7004 swing_height, 7005 stand_height
  SET  7101 fsm_id, 7102 balance_mode, 7103 swing_height, 7104 stand_height,
       7105 velocity (+duration dead-man), 7107 speed_mode (g1_mode.py --speed)
Not served (RPC_ERR_SERVER_API_NOT_IMPL, as the SDK answers unknown ids): 7006
GetPhase (deprecated, reply format unknown) and 7106 SetArmTask; no live code calls them.

FSM ids (lib/g1_mode.py): 0 zero torque, 1 damp, 4 lock stand, 500 normal, 801 run.
velocity() is ZERO outside the walking FSMs; posture() names what the policy should do.
"""
import json
import threading
import time

API_GET_FSM_ID, API_GET_FSM_MODE, API_GET_BALANCE_MODE = 7001, 7002, 7003
API_GET_SWING_HEIGHT, API_GET_STAND_HEIGHT = 7004, 7005
API_SET_FSM_ID, API_SET_BALANCE_MODE, API_SET_SWING_HEIGHT = 7101, 7102, 7103
API_SET_STAND_HEIGHT, API_SET_VELOCITY, API_SET_SPEED_MODE = 7104, 7105, 7107

ERR_PARAM = 3204       # RPC_ERR_SERVER_API_PARAMETER (rpc/internal.py)
ERR_FSM_STATE = 7301   # what the robot answers 7102/7103/7104 in 500/801 (g1_mode.py, measured)
ZERO = (0.0, 0.0, 0.0)

FSM_ZERO, FSM_DAMP, FSM_LOCK, FSM_NORMAL, FSM_RUN = 0, 1, 4, 500, 801
# ponytail: 802 = run on 29-dof ai_sport (g1_mode.py --fsm help); other ids (2 squat,
# 3 sit, 200 start) are not walking states here, so the robot holds still in them.
WALKING = (FSM_NORMAL, FSM_RUN, 802)
SPEED_MODES = range(4)  # SetSpeedMode's 0-3 index (operator_limits speed_profiles)


def _data(parameter, kind):
    """{"data": x} -> kind(x); raises ValueError/KeyError/TypeError on a bad payload."""
    v = json.loads(parameter)["data"]
    if isinstance(v, bool):
        raise TypeError
    return kind(v)


class LocoState:
    """The loco service's state: FSM id, speed mode, gait settings and the velocity
    command with the SDK's `duration` dead-man. Handlers take the request's parameter
    JSON and return (code, data JSON), as rpc.Server calls them."""

    def __init__(self, clock=time.monotonic, fsm_id=FSM_NORMAL):
        # ponytail: default 500, because the sim boots standing under the walking policy, and a standing
        # robot on the remote's regular mode reads 500. Not measured at boot on the real G1.
        self._clock = clock
        self._lock = threading.Lock()
        self._vel, self._until = ZERO, 0.0
        self.fsm_id = fsm_id
        self.speed_mode = None  # never set: the firmware's own default, which the SDK cannot read back
        # ponytail: readbacks of a standing robot. Not measured. fsm_mode=0 is the value
        # tests/test_agent.py and awesome-humanoid e2e/robot_sim.py fake. balance_mode 0 is
        # "balance stand" (g1_loco_query.py). The swing and stand heights are guesses.
        self.fsm_mode, self.balance_mode = 0, 0
        self.swing_height, self.stand_height = 0.08, 0.75

    # ---- what the sim reads -------------------------------------------------------------
    def velocity(self):
        with self._lock:
            live = self.fsm_id in WALKING and self._clock() < self._until
            return self._vel if live else ZERO

    def posture(self):
        """What the policy node should do: "walk" (run the policy), "lock" (hold the stand
        pose stiffly, no balance), "damp" (joints damped, the robot sags), "zero" (limp)."""
        f = self.fsm_id
        return ("walk" if f in WALKING else "zero" if f == FSM_ZERO
                else "damp" if f == FSM_DAMP else "lock")

    def handlers(self):
        """api id -> handler: everything serve() registers."""
        get = lambda attr: (lambda _p: (0, json.dumps({"data": getattr(self, attr)})))
        return {
            API_GET_FSM_ID: get("fsm_id"), API_GET_FSM_MODE: get("fsm_mode"),
            API_GET_BALANCE_MODE: get("balance_mode"),
            API_GET_SWING_HEIGHT: get("swing_height"), API_GET_STAND_HEIGHT: get("stand_height"),
            API_SET_FSM_ID: self.on_set_fsm_id, API_SET_VELOCITY: self.on_set_velocity,
            API_SET_BALANCE_MODE: self._gait_setter("balance_mode", int),
            API_SET_SWING_HEIGHT: self._gait_setter("swing_height", float),
            API_SET_STAND_HEIGHT: self._gait_setter("stand_height", float),
            API_SET_SPEED_MODE: self.on_set_speed_mode,
        }

    # ---- handlers -------------------------------------------------------------------------
    def on_set_velocity(self, parameter):
        try:
            p = json.loads(parameter)
            vel = tuple(float(v) for v in p["velocity"])
            duration = float(p.get("duration", 1.0))
            if len(vel) != 3 or duration < 0:
                raise ValueError
        except (ValueError, KeyError, TypeError):
            return ERR_PARAM, ""
        # ponytail: accepted (code 0) in every FSM. velocity() ignores it outside WALKING.
        # What the firmware answers there is unknown.
        with self._lock:
            if vel != self._vel:  # log changes only: the pc resends at ~10 Hz
                print(f"[loco] velocity {vel} for {duration:.2f} s", flush=True)
            self._vel, self._until = vel, self._clock() + duration
        return 0, ""

    def on_set_fsm_id(self, parameter):
        try:
            fsm_id = _data(parameter, int)
        except (ValueError, KeyError, TypeError):
            return ERR_PARAM, ""
        with self._lock:
            if fsm_id not in WALKING:  # a continuous Move (864000 s) must not resume on return to 500
                self._vel, self._until = ZERO, 0.0
            self.fsm_id = fsm_id
        print(f"[loco] fsm_id {fsm_id} -> {self.posture()}", flush=True)
        return 0, ""

    def on_set_speed_mode(self, parameter):
        try:
            mode = _data(parameter, int)
            if mode not in SPEED_MODES:
                raise ValueError  # ponytail: range per operator_limits; firmware's reply unknown
        except (ValueError, KeyError, TypeError):
            return ERR_PARAM, ""
        self.speed_mode = mode
        print(f"[loco] speed_mode {mode}", flush=True)
        return 0, ""

    def _gait_setter(self, attr, kind):
        def handler(parameter):
            if self.fsm_id in (FSM_NORMAL, FSM_RUN):
                return ERR_FSM_STATE, ""
            try:
                setattr(self, attr, _data(parameter, kind))
            except (ValueError, KeyError, TypeError):
                return ERR_PARAM, ""
            # ponytail: accepted outside 500/801. The firmware's answer there is not measured.
            return 0, ""
        return handler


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
    for api_id, handler in state.handlers().items():
        srv._RegistHandler(api_id, handler, False)
    srv.Init()
    srv.Start(False)
    return srv

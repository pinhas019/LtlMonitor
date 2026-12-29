"""arm_sdk.ArmSdk: the rt/arm_sdk weight blend and rt/lowstate's motor order. Pure, no DDS."""
from arm_sdk import G1_MOTORS, STALE_S, ArmSdk


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def cmd(q=0.5):
    return [q] * 35


NAMES = ["left_knee_joint", "waist_yaw_joint", "left_elbow_joint", "right_wrist_yaw_joint"]
LOCO = [0.3, 0.0, 0.97, 0.0]


def test_weight_zero_leaves_the_loco_targets():
    a = ArmSdk(Clock())
    assert a.blend(NAMES, LOCO) == LOCO
    a.on_cmd(cmd(), 0.0)
    assert a.blend(NAMES, LOCO) == LOCO


def test_weight_blends_the_upper_body_never_the_legs():
    a = ArmSdk(Clock())
    a.on_cmd(cmd(0.5), 0.5)
    out = a.blend(NAMES, LOCO)
    assert out[0] == 0.3                                   # a leg: never arm_sdk's
    assert out[1] == 0.25 and abs(out[2] - 0.735) < 1e-9 and out[3] == 0.25
    a.on_cmd(cmd(0.5), 1.0)
    assert a.blend(NAMES, LOCO)[1:] == [0.5, 0.5, 0.5]


def test_weight_is_clamped_and_a_silent_sender_hands_back():
    c = Clock()
    a = ArmSdk(c)
    a.on_cmd(cmd(), 3.0)
    assert a.weight() == 1.0
    c.t = STALE_S + 0.01
    assert a.weight() == 0.0 and a.blend(NAMES, LOCO) == LOCO


def test_lowstate_is_the_29_motor_order_with_the_locked_waist_at_zero():
    assert len(G1_MOTORS) == 29
    assert G1_MOTORS[12] == "waist_yaw_joint" and G1_MOTORS[15] == "left_shoulder_pitch_joint"
    assert G1_MOTORS[22] == "right_shoulder_pitch_joint" and G1_MOTORS[28] == "right_wrist_yaw_joint"
    rows = ArmSdk.lowstate({"left_elbow_joint": 1.0}, {"left_elbow_joint": 2.0})
    assert rows[18] == (1.0, 2.0) and rows[13] == (0.0, 0.0)

"""G1 sim: mujoco_ros2_control + stock plugins. No hand-written bridge.

  /odom                      nav_msgs/Odometry   mujoco_ros2_control core (free joint), truth
  /t265/odom/sample          t265_odom.py: the real T265's topic, with its kind of drift;
                             the navigator reads it, as on the robot
  /joint_states              joint_state_broadcaster
  /position_controller/commands  <- policy_node (27 joint targets, 50 Hz)
  /camera/color/image_raw, /camera/color/camera_info   CameraPlugin, head camera, 640x480
                             (the pc's Depth Anything turns it into /depth_anything/points)
  /camera/aligned_depth_to_color/image_raw   the render's depth (32FC1 m): the pick's depth
  /push/apply_wrench         ExternalWrenchPlugin "push" (the harness's shove)
  /path_manager/reset_odom_origin  "sim-start", once, 15 s after start: a (re)started sim
                             puts the robot back at (0,0); a navigator still running from
                             before re-snaps its origin instead of steering to stale goals.
"""
import os
import re

from launch import LaunchDescription
from launch.actions import ExecuteProcess, Shutdown, TimerAction
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterFile

HERE = os.path.dirname(os.path.abspath(__file__))
URDF = os.environ.get("G1_URDF", "/opt/g1/g1.urdf")
HEADLESS = os.environ.get("SIM_HEADLESS", "true")  # "false": MuJoCo viewer on $DISPLAY


def generate_launch_description():
    with open(URDF, encoding="utf-8") as f:
        description = {"robot_description": f.read().replace(
            '<param name="headless">true</param>', f'<param name="headless">{HEADLESS}</param>')}
    controllers = os.path.join(HERE, "controllers.yaml")
    sim = Node(
        package="mujoco_ros2_control", executable="ros2_control_node", output="both",
        parameters=[description, ParameterFile(controllers),
                    ParameterFile(os.path.join(HERE, "plugins.yaml"))],
        remappings=[("~/robot_description", "/robot_description")],  # humble
        on_exit=Shutdown())
    spawners = [Node(package="controller_manager", executable="spawner", output="both",
                     arguments=[c, "--param-file", controllers])
                for c in ("joint_state_broadcaster", "position_controller")]
    # After the policy's reset to "stand". Waits up to 60 s for a navigator; none: no-op.
    renav = TimerAction(period=15.0, actions=[ExecuteProcess(output="both", cmd=[
        "timeout", "60", "ros2", "topic", "pub", "-w", "1", "--once",
        "/path_manager/reset_odom_origin", "std_msgs/msg/String", "{data: sim-start}"])])
    # SIM_T265=0 (console mode): the G1 agent's `bridge` row runs it, as on the robot
    t265 = ([ExecuteProcess(output="both", cmd=["python3", "-u", os.path.join(HERE, "t265_odom.py")])]
            if os.environ.get("SIM_T265", "1") != "0" else [])
    # The MJCF this sim runs (the URDF's mujoco_model), latched: sensors that ray-cast the
    # scene themselves (mid360.py, run by the G1 agent's lidar row) load the same one.
    model = re.search(r'<param name="mujoco_model">([^<]+)<', description["robot_description"]).group(1)
    scene = ExecuteProcess(output="log", cmd=[
        "ros2", "topic", "pub", "--qos-durability", "transient_local", "--qos-reliability",
        "reliable", "-r", "0.2", "/sim/mujoco_model", "std_msgs/msg/String", f"{{data: '{model}'}}"])
    return LaunchDescription([sim, *spawners, renav, *t265, scene])

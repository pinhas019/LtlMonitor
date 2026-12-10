"""G1 sim: mujoco_ros2_control + stock plugins + depth_image_proc. No hand-written bridge.

  /odom                      nav_msgs/Odometry   mujoco_ros2_control core (free joint)
  /joint_states              joint_state_broadcaster
  /position_controller/commands  <- policy_node (27 joint targets, 50 Hz)
  /depth_anything/points     PointCloud2, camera_color_optical_frame, reliable (CameraPlugin
                             depth -> depth_image_proc point_cloud_xyz -> topic_tools relay)
  /camera/color/image_raw, /camera/aligned_depth_to_color/image_raw,
  /depth_anything/color_image, /depth_anything/depth_colormap   camera_feeds.py (the real
                             robot's and pc app's names: the nav GUI's camera panels)
  /push/apply_wrench         ExternalWrenchPlugin "push" (the harness's shove)
  /path_manager/reset_odom_origin  "sim-start", once, 15 s after start: a (re)started sim
                             puts the robot back at (0,0); a navigator still running from
                             before re-snaps its origin instead of steering to stale goals.
"""
import os

from launch import LaunchDescription
from launch.actions import ExecuteProcess, Shutdown, TimerAction
from launch_ros.actions import Node
from launch_ros.parameter_descriptions import ParameterFile

HERE = os.path.dirname(os.path.abspath(__file__))
URDF = os.environ.get("G1_URDF", "/opt/g1/g1.urdf")
HEADLESS = os.environ.get("SIM_HEADLESS", "true")  # "false": MuJoCo viewer on $DISPLAY


def generate_launch_description():
    with open(URDF) as f:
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
    cloud = Node(package="depth_image_proc", executable="point_cloud_xyz_node", output="both",
                 remappings=[("image_rect", "/sim/camera/depth"),
                             ("camera_info", "/sim/camera/camera_info"),
                             ("points", "/sim/camera/points")])
    # depth_image_proc publishes best-effort (SensorDataQoS, hardcoded on humble); the pc's
    # /depth_anything/points and the monitor's subscription are reliable.
    relay = Node(package="topic_tools", executable="relay", output="both",
                 parameters=[{"input_topic": "/sim/camera/points",
                              "output_topic": "/depth_anything/points",
                              "qos_overrides./depth_anything/points.publisher.reliability":
                                  "reliable"}])
    # After the policy's reset to "stand". Waits up to 60 s for a navigator; none: no-op.
    renav = TimerAction(period=15.0, actions=[ExecuteProcess(output="both", cmd=[
        "timeout", "60", "ros2", "topic", "pub", "-w", "1", "--once",
        "/path_manager/reset_odom_origin", "std_msgs/msg/String", "{data: sim-start}"])])
    feeds = ExecuteProcess(output="both", cmd=["python3", os.path.join(HERE, "camera_feeds.py")])
    return LaunchDescription([sim, *spawners, cloud, relay, renav, feeds])

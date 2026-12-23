#!/usr/bin/env python3
"""The maps this sim can load (/opt/g1/maps.yaml, built by make_scene.py) and the switch
between them. Latched /sim/maps: {"maps": [...], "current": name}. /sim/select_map
(String: a name) -> writes the map for ros/sim_loop.sh and stops the running sim, which
the loop restarts with it."""
import json
import os
import signal

import yaml

MAPS = "/opt/g1/maps.yaml"
STATE = "/tmp/sim"


def current(maps, urdf):
    return next((n for n, u in maps.items() if u == urdf), os.path.basename(urdf))


def main():
    import rclpy
    from rclpy.qos import DurabilityPolicy, QoSProfile, ReliabilityPolicy
    from std_msgs.msg import String

    with open(MAPS, encoding="utf-8") as f:
        maps = yaml.safe_load(f)
    rclpy.init()
    node = rclpy.create_node("sim_map_selector")
    latched = QoSProfile(depth=1, durability=DurabilityPolicy.TRANSIENT_LOCAL,
                         reliability=ReliabilityPolicy.RELIABLE)
    pub = node.create_publisher(String, "/sim/maps", latched)

    def announce():
        with open(f"{STATE}/map", encoding="utf-8") as f:
            urdf = f.read().strip()
        pub.publish(String(data=json.dumps({"maps": list(maps), "current": current(maps, urdf)})))

    def on_select(m):
        name = m.data.strip()
        if name not in maps:
            node.get_logger().warning(f"no map {name!r}; have {list(maps)}")
            return
        with open(f"{STATE}/map.new", "w", encoding="utf-8") as f:
            f.write(maps[name] + "\n")
        os.replace(f"{STATE}/map.new", f"{STATE}/map")
        open(f"{STATE}/switch", "w", encoding="utf-8").close()
        announce()
        with open(f"{STATE}/launch.pid", encoding="utf-8") as f:
            # SIGTERM: a background job of a non-interactive bash ignores SIGINT
            os.kill(int(f.read()), signal.SIGTERM)   # ros2 launch stops the sim; the loop restarts it
        node.get_logger().info(f"map -> {name}")

    node.create_subscription(String, "/sim/select_map", on_select, 1)
    announce()
    rclpy.spin(node)


if __name__ == "__main__":
    main()

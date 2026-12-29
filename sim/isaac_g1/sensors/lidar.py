"""Rotary RTX lidar: evenly spaced beams, one firing per azimuth step."""
from ..geometry import linspace
from .base import SENSORS, Sensor

CORE = "omni:sensor:Core:"


@SENSORS.register("rtx_lidar")
class RtxLidar(Sensor):
    def __init__(self, *, beams, elevation_deg, azimuth_steps, hz, range_m, draw, **base):
        super().__init__(**base)
        self.beams, self.elevation_deg, self.azimuth_steps = beams, elevation_deg, azimuth_steps
        self.hz, self.range_m, self.draw = hz, range_m, draw
        self.sensor = None

    def attributes(self):
        emitter = CORE + "emitterState:s001:"  # each array has one entry per beam
        return {
            CORE + "scanRateBaseHz": self.hz,
            CORE + "patternFiringRateHz": self.azimuth_steps * self.hz,
            CORE + "nearRangeM": self.range_m[0],
            CORE + "farRangeM": self.range_m[1],
            CORE + "numberOfEmitters": self.beams,
            CORE + "numberOfChannels": self.beams,
            emitter + "azimuthDeg": [0.0] * self.beams,
            emitter + "elevationDeg": linspace(*self.elevation_deg, self.beams),
            emitter + "channelId": list(range(1, self.beams + 1)),
            emitter + "fireTimeNs": [0] * self.beams,
        }

    def attach(self, stage, mount):
        import isaacsim.core.experimental.utils.app as app_utils
        app_utils.enable_extension("isaacsim.sensors.rtx.nodes")  # the draw writer
        from isaacsim.sensors.experimental.rtx import Lidar, LidarSensor

        lidar = Lidar(f"{mount.parent}/{self.name}", tick_rate=float(self.hz),
                      attributes=self.attributes())
        lidar.set_local_poses(translations=[mount.pos], orientations=[mount.quat])
        self.sensor = LidarSensor(lidar, annotators=["generic-model-output"])
        if self.draw:
            self.sensor.attach_writer("draw-point-cloud", **self.draw)

    def check(self, out_dir):
        from isaacsim.sensors.experimental.rtx import parse_generic_model_output_data

        raw = self.sensor.get_data("generic-model-output")[0]
        points = 0 if raw is None else int(parse_generic_model_output_data(raw).numElements)
        return points > 0, f"{points} points"

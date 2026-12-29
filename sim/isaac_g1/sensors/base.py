from abc import ABC, abstractmethod

from ..registry import Registry

SENSORS = Registry()


class Sensor(ABC):
    """`mount` is a name the robot config defines; the sensor never sees a link name."""

    def __init__(self, *, name, mount):
        self.name, self.mount = name, mount

    @abstractmethod
    def attach(self, stage, mount):
        """Create the sensor at a geometry.Mount."""

    @abstractmethod
    def check(self, out_dir):
        """(has real data, one-line detail). May save files to out_dir."""

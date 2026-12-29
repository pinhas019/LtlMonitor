"""Importing the package registers every sensor type. A new sensor = a new file and a line here."""
from .base import SENSORS, Sensor  # noqa: F401
from . import camera, lidar  # noqa: F401

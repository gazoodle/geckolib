"""
Automation support for the Onzen salt water system.

The Onzen has no user demand, so it isn't found by the output scan. The spa
pack runs it on a schedule from one of its outputs, and this class reports
that schedule and whether the pack is asking the output to run. It is read
only: what the pack's remote command fields do is not yet known (issue #32).
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from .base import GeckoAutomationFacadeBase
from .sensors import GeckoBinarySensor, GeckoSensor

if TYPE_CHECKING:
    from geckolib.automation.async_facade import GeckoAsyncFacade
    from geckolib.driver.accessor import GeckoStructAccessor

_LOGGER = logging.getLogger(__name__)

ONZEN_OUTPUT = "ONZEN"

# The pack structure renamed these fields from Onzen... to ProgOut... at
# config 64 / log 64 and kept them at the same positions, so each sensor lists
# the newer key first and then the older one.
SCHEDULE_SENSORS = (
    ("Onzen Start", ("ProgOutStart", "OnzenStart")),
    ("Onzen Duration", ("ProgOutDur", "OnzenDur")),
    ("Onzen Runs Per Day", ("ProgOutFreq", "OnzenFreq")),
)
RUNNING_KEYS = ("ProgOutputRequest", "Onzen")

# Fields whose meaning isn't known yet. They are shown as the pack reports
# them, so that users can compare them with what their app and keypad say.
PACK_VIEW_KEYS = (
    "ProgOutAccessory",
    "ProgOutputUserOff",
    "ProgOutputAccess",
    "OnzenAccess",
    "RemoteProgOutputAction",
    "RemoteOnzenAction",
    "RemoteProgOutputDur",
    "RemoteOnzenDur",
)


class GeckoOnzen(GeckoAutomationFacadeBase):
    """The Onzen salt water system, if the spa has one."""

    def __init__(self, facade: GeckoAsyncFacade) -> None:
        """Initialize the Onzen class."""
        super().__init__(facade, "Onzen", ONZEN_OUTPUT)
        self._sensors: list[GeckoSensor] = []
        self._binary_sensors: list[GeckoBinarySensor] = []

        # The schedule fields are in the structure of every spa with a recent
        # enough pack, so the only sign that an Onzen is fitted is an output
        # that is configured to drive it.
        accessors = self._spa.accessors
        self._outputs = [
            output
            for output in self._spa.struct.all_outputs
            if output in accessors and accessors[output].value == ONZEN_OUTPUT
        ]
        if not self._outputs:
            return
        self.set_availability(is_available=True)

        for name, keys in SCHEDULE_SENSORS:
            accessor = self._first_accessor(keys)
            if accessor is not None:
                self._sensors.append(GeckoSensor(facade, name, accessor))

        running = self._first_accessor(RUNNING_KEYS)
        if running is not None:
            self._binary_sensors.append(GeckoBinarySensor(facade, "Onzen", running))

    def _first_accessor(self, keys: tuple[str, ...]) -> GeckoStructAccessor | None:
        accessors = self._spa.accessors
        return next((accessors[key] for key in keys if key in accessors), None)

    @property
    def sensors(self) -> list[GeckoSensor]:
        """Get the schedule sensors: start time, duration and runs per day."""
        return self._sensors

    @property
    def binary_sensors(self) -> list[GeckoBinarySensor]:
        """Get the sensor that says whether the Onzen is being asked to run."""
        return self._binary_sensors

    def __str__(self) -> str:
        """Describe the Onzen as the spa pack sees it."""
        if not self.is_available:
            return f"{self.name}: Not present"
        accessors = self._spa.accessors
        running = [
            "running" if sensor.is_on else "idle" for sensor in self._binary_sensors
        ]
        return (
            f"{self.name}: on {', '.join(self._outputs)}, "
            + ", ".join([*running, *(f"{sensor}" for sensor in self._sensors)])
            + ". Pack view: "
            + ", ".join(
                f"{key}={accessors[key].value}"
                for key in PACK_VIEW_KEYS
                if key in accessors
            )
        )

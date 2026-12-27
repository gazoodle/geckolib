"""Library to communicate with Gecko Alliance products via the in.touch2 module."""

import logging
from typing import TYPE_CHECKING, Any

from ._version import VERSION
from .async_locator import GeckoAsyncLocator
from .async_spa import GeckoAsyncSpa
from .async_spa_descriptor import GeckoAsyncSpaDescriptor
from .async_spa_manager import GeckoAsyncSpaMan
from .async_taskman import GeckoAsyncTaskMan
from .async_tasks import AsyncTasks
from .automation import (
    BainUltra,
    GeckoAsyncFacade,
    GeckoAutomationBase,
    GeckoAutomationFacadeBase,
    GeckoBinarySensor,
    GeckoBlower,
    GeckoBubbleGenerator,
    GeckoButton,
    GeckoErrorSensor,
    GeckoHeatPump,
    GeckoInGrid,
    GeckoInMix,
    GeckoInMixSynchro,
    GeckoInMixZone,
    GeckoKeypad,
    GeckoLight,
    GeckoNumber,
    GeckoPump,
    GeckoReminders,
    GeckoSensor,
    GeckoSwitch,
    GeckoWaterCare,
    GeckoWaterfall,
    GeckoWaterHeater,
    GeckoWaterHeaterAbstract,
    MrSteam,
)
from .config import GeckoConfig
from .const import GeckoConstants
from .driver import (
    MAX_CHANNEL,
    MIN_CHANNEL,
    GeckoAddWatercareScheduleProtocolHandler,
    GeckoAsyncPartialStatusBlockProtocolHandler,
    GeckoAsyncStructure,
    GeckoBoolStructAccessor,
    GeckoByteStructAccessor,
    GeckoChangeChannelProtocolHandler,
    GeckoConfigFileProtocolHandler,
    GeckoDeleteWatercareScheduleProtocolHandler,
    GeckoEnumStructAccessor,
    GeckoGetChannelProtocolHandler,
    GeckoGetWatercareModeProtocolHandler,
    GeckoGetWatercareScheduleListProtocolHandler,
    GeckoHelloProtocolHandler,
    GeckoModifyWatercareScheduleProtocolHandler,
    GeckoPackCommandProtocolHandler,
    GeckoPacketProtocolHandler,
    GeckoPingProtocolHandler,
    GeckoRemindersProtocolHandler,
    GeckoReminderType,
    GeckoScheduleDay,
    GeckoSetWatercareModeProtocolHandler,
    GeckoStatusBlockProtocolHandler,
    GeckoStructAccessor,
    GeckoUdpProtocolHandler,
    GeckoUpdateFirmwareProtocolHandler,
    GeckoVersionProtocolHandler,
    GeckoWatercareSchedule,
    GeckoWatercareScheduleManager,
    GeckoWatercareScheduleType,
    GeckoWordStructAccessor,
    Observable,
)
from .spa_events import GeckoSpaEvent
from .spa_state import GeckoSpaState
from .utils import GeckoShell, GeckoSimulator, GeckoSnapshot

if TYPE_CHECKING:
    from .utils import CUI

# Module logger, uses the library name (at this time it was geckolib) and it
# is silent unless required ...
logging.getLogger(__name__).addHandler(logging.NullHandler())

__version__ = VERSION


def __getattr__(name: str) -> Any:
    """
    Import the CUI on demand.

    It needs curses, which isn't part of the standard library on Windows, so
    importing it eagerly would stop the rest of the library being used there.
    """
    if name == "CUI":
        from .utils import CUI  # noqa: PLC0415

        return CUI
    msg = f"module {__name__!r} has no attribute {name!r}"
    raise AttributeError(msg)


__all__ = [
    "CUI",
    "MAX_CHANNEL",
    "MIN_CHANNEL",
    "VERSION",
    "AsyncTasks",
    "BainUltra",
    "GeckoAddWatercareScheduleProtocolHandler",
    "GeckoAsyncFacade",
    "GeckoAsyncLocator",
    "GeckoAsyncPartialStatusBlockProtocolHandler",
    "GeckoAsyncSpa",
    "GeckoAsyncSpaDescriptor",
    "GeckoAsyncSpaMan",
    "GeckoAsyncStructure",
    "GeckoAsyncTaskMan",
    "GeckoAutomationBase",
    "GeckoAutomationFacadeBase",
    "GeckoBinarySensor",
    "GeckoBlower",
    "GeckoBoolStructAccessor",
    "GeckoBubbleGenerator",
    "GeckoButton",
    "GeckoByteStructAccessor",
    "GeckoChangeChannelProtocolHandler",
    "GeckoConfig",
    "GeckoConfigFileProtocolHandler",
    "GeckoConstants",
    "GeckoDeleteWatercareScheduleProtocolHandler",
    "GeckoEnumStructAccessor",
    "GeckoErrorSensor",
    "GeckoGetChannelProtocolHandler",
    "GeckoGetWatercareModeProtocolHandler",
    "GeckoGetWatercareScheduleListProtocolHandler",
    "GeckoHeatPump",
    "GeckoHelloProtocolHandler",
    "GeckoInGrid",
    "GeckoInMix",
    "GeckoInMixSynchro",
    "GeckoInMixZone",
    "GeckoKeypad",
    "GeckoLight",
    "GeckoModifyWatercareScheduleProtocolHandler",
    "GeckoNumber",
    "GeckoPackCommandProtocolHandler",
    "GeckoPacketProtocolHandler",
    "GeckoPingProtocolHandler",
    "GeckoPump",
    "GeckoReminderType",
    "GeckoReminders",
    "GeckoRemindersProtocolHandler",
    "GeckoScheduleDay",
    "GeckoSensor",
    "GeckoSetWatercareModeProtocolHandler",
    "GeckoShell",
    "GeckoSimulator",
    "GeckoSnapshot",
    "GeckoSpaEvent",
    "GeckoSpaState",
    "GeckoStatusBlockProtocolHandler",
    "GeckoStructAccessor",
    "GeckoSwitch",
    "GeckoUdpProtocolHandler",
    "GeckoUpdateFirmwareProtocolHandler",
    "GeckoVersionProtocolHandler",
    "GeckoWaterCare",
    "GeckoWaterHeater",
    "GeckoWaterHeaterAbstract",
    "GeckoWatercareSchedule",
    "GeckoWatercareScheduleManager",
    "GeckoWatercareScheduleType",
    "GeckoWaterfall",
    "GeckoWordStructAccessor",
    "MrSteam",
    "Observable",
]

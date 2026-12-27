"""GeckoAsyncSpa: core."""

import asyncio
import importlib
import logging
import time
from datetime import datetime
from functools import partial
from types import ModuleType
from typing import Any

from geckolib.async_spa_descriptor import GeckoAsyncSpaDescriptor
from geckolib.async_taskman import GeckoAsyncTaskMan
from geckolib.config import GeckoConfig
from geckolib.driver import (
    GeckoAsyncStructure,
    GeckoAsyncUdpProtocol,
    GeckoPackCommandProtocolHandler,
    Observable,
)
from geckolib.driver.accessor import GeckoStructAccessor
from geckolib.driver.async_spastruct import INMIX_PACKTYPE
from geckolib.spa_events import GeckoSpaEvent

_LOGGER = logging.getLogger(__name__)


class GeckoAsyncSpaCore(Observable):
    """The state of a spa connection, and the write that everything else uses."""

    def __init__(
        self,
        client_id: bytes,
        spa_descriptor: GeckoAsyncSpaDescriptor,
        taskman: GeckoAsyncTaskMan,
        event_handler: GeckoSpaEvent.CallBack,
    ) -> None:
        """Initialize the spa class."""
        super().__init__()

        self.client_id = client_id
        self.descriptor = spa_descriptor
        self._taskman = taskman
        self._event_handler: GeckoSpaEvent.CallBack = event_handler

        self._con_lost: asyncio.Event = asyncio.Event()
        self._transport: asyncio.BaseTransport | None = None
        self._protocol: GeckoAsyncUdpProtocol | None = None
        self._is_connected = False

        self.intouch_version_en = ""
        self.intouch_version_co = ""

        self.channel = 0
        self.signal = 0

        self.config_version = 0
        self.log_version = 0

        self.pack_type = ""

        self.pack = None
        self.version = ""
        self.config_number = 0

        self.struct: GeckoAsyncStructure = GeckoAsyncStructure(self.async_on_set_value)
        self._last_ping: float | None = None
        self._last_ping_at: datetime | None = None
        self._last_statp_at: datetime | None = None
        self._last_statp_monotonic: float | None = None
        self._last_data_at: datetime | None = None
        self._consecutive_stale_resyncs: int = 0
        self._needs_reload: bool = False

    @property
    def sendparms(self) -> tuple:
        """Get send parms suitable for the send() API."""
        return (
            self.descriptor.destination[0],
            self.descriptor.destination[1],
            self.descriptor.identifier,
            self.client_id,
        )

    @property
    def is_connected(self) -> bool:
        """Is this spa connected."""
        return self._is_connected

    @property
    def revision(self) -> str:
        """Get the revision of the spa pack structure."""
        assert self.struct.pack_class is not None  # noqa: S101
        return self.struct.pack_class.revision

    async def _async_import_module(
        self, loop: asyncio.AbstractEventLoop, module: str
    ) -> ModuleType:
        return await loop.run_in_executor(
            None, partial(importlib.import_module, module)
        )

    @property
    def isopen(self) -> bool:
        """Return True if the spa has a UDP socket with the in.touch EN module."""
        if self._protocol is None:
            return False
        return self._protocol.isopen

    @property
    def is_responding_to_pings(self) -> bool:
        """Is the remote end responding to pings."""
        if self._last_ping is None:
            return False
        # Allow twice as much time as ping frequency to make sure boundary tests
        # are successful
        return (
            time.monotonic() - self._last_ping
        ) < GeckoConfig.PING_DEVICE_NOT_RESPONDING_TIMEOUT_IN_SECONDS

    @property
    def last_ping_at(self) -> datetime | None:
        """The datetime of the last successful ping response or None."""
        return self._last_ping_at

    @property
    def last_statp_at(self) -> datetime | None:
        """The datetime of the last STATP partial status update or None."""
        return self._last_statp_at

    @property
    def last_data_at(self) -> datetime | None:
        """
        The datetime of the last state-bearing data or None.

        Refreshed by STATP partial status updates and by status block
        (re)reads, so it reflects how fresh our copy of the spa state is.
        """
        return self._last_data_at

    def _pack_identity_at(self, pos: int) -> tuple[int, int, int]:
        """
        Get the pack type, config and log versions to quote for a write at pos.

        The inMix accessory is a pack in its own right, with its own block of
        the status data. A write into that block that quotes the main spa
        pack is acknowledged by the in.touch2 module, but then thrown away.
        """
        inmix_log = self.struct.inmix_log_class
        inmix_config = self.struct.inmix_config_class
        if (
            inmix_log is not None
            and inmix_config is not None
            and inmix_log.begin <= pos < inmix_log.end
        ):
            return (INMIX_PACKTYPE, inmix_config.version, inmix_log.version)
        return (self.pack_type, self.config_version, self.log_version)

    async def async_on_set_value(self, pos: int, length: int, newvalue: Any) -> None:
        """Set the data block to a specific value."""
        try:
            assert self._protocol is not None  # noqa: S101
            if not self.is_connected:
                _LOGGER.warning("Cannot set value when spa not connected")
                return
            if not self.is_responding_to_pings:
                _LOGGER.debug("Cannot set value when spa not responding to pings")
                return

            pack_command_handler = await self._protocol.get(
                lambda: GeckoPackCommandProtocolHandler.set_value(
                    self._protocol.get_and_increment_sequence_counter(command=True),
                    *self._pack_identity_at(pos),
                    pos,
                    length,
                    newvalue,
                    parms=self.sendparms,
                ),
                None,
                1,
            )

            if pack_command_handler is not None:
                self.struct.replace_status_block_segment(
                    pos, GeckoStructAccessor.pack_data(length, newvalue)
                )
            else:
                _LOGGER.error("Cannot set value, protocol retry time exceeded")
                await self._event_handler(
                    GeckoSpaEvent.ERROR_PROTOCOL_RETRY_TIME_EXCEEDED
                )

        except asyncio.CancelledError:
            _LOGGER.debug("Async set value cancelled")
            raise
        except Exception:
            _LOGGER.exception("Async set value caught exception")
            raise

    @property
    def accessors(self) -> dict:
        """Get the accessors dictionary for this spa."""
        return self.struct.accessors

    def get_snapshot_data(self) -> dict:
        """Get the snapshot data for this spa."""
        data = self.struct.get_snapshot_data()
        data.update(
            {
                "intouch version EN": self.intouch_version_en,
                "intouch version CO": self.intouch_version_co,
            }
        )
        return data

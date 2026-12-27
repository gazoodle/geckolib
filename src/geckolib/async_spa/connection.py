"""GeckoAsyncSpa: connection."""

import asyncio
import logging
import socket
from datetime import UTC, datetime
from typing import Any

from geckolib.config import config_sleep, release_config_change_waiters, set_config_mode
from geckolib.const import GeckoConstants
from geckolib.driver import (
    GeckoAsyncPartialStatusBlockProtocolHandler,
    GeckoAsyncUdpProtocol,
    GeckoConfigFileProtocolHandler,
    GeckoPacketProtocolHandler,
    GeckoRFErrProtocolHandler,
    GeckoStatusBlockProtocolHandler,
    GeckoUnhandledProtocolHandler,
    GeckoVersionProtocolHandler,
    GeckoWatercareErrorHandler,
)
from geckolib.spa_events import GeckoSpaEvent

from .sync import GeckoAsyncSpaSync

_LOGGER = logging.getLogger(__name__)


class GeckoAsyncSpa(GeckoAsyncSpaSync):
    """
    GeckoAsyncSpa class.

    Manage an instance of a spa, and is the main point of contact for control and
    monitoring. Uses the declarations found in pack/* to build an object that
    exposes the properties and capabilities of your spa. This class should only
    be used via a Facade which hides the implementation details.
    """

    def _get_version_handler_func(self) -> GeckoVersionProtocolHandler:
        assert self._protocol is not None  # noqa: S101
        return GeckoVersionProtocolHandler.request(
            self._protocol.get_and_increment_sequence_counter(),
            parms=self.sendparms,
        )

    def _get_config_file_handler_func(self) -> GeckoConfigFileProtocolHandler:
        assert self._protocol is not None  # noqa: S101
        return GeckoConfigFileProtocolHandler.request(
            self._protocol.get_and_increment_sequence_counter(),
            parms=self.sendparms,
        )

    async def _async_on_rferr(
        self, handler: GeckoRFErrProtocolHandler, _sender: tuple
    ) -> None:
        await self._event_handler(GeckoSpaEvent.ERROR_RF_ERROR)
        # If we've had too many RFErr messages, then we bail waiting for user action
        if handler.total_error_count > GeckoConstants.MAX_RF_ERRORS_BEFORE_HALT:
            _LOGGER.error(
                (
                    "Spa %s has too many RF errors, so disconnecting "
                    "awaiting user intervention"
                ),
                self.descriptor.name,
            )
            await self._event_handler(GeckoSpaEvent.ERROR_TOO_MANY_RF_ERRORS)
            set_config_mode(active=False)

    async def _connect(self) -> None:
        loop = asyncio.get_running_loop()
        self._con_lost.clear()

        self._transport, _protocol = await loop.create_datagram_endpoint(
            lambda: GeckoAsyncUdpProtocol(
                self._taskman,
                self._con_lost,
                (self.descriptor.destination[0], self.descriptor.destination[1]),
            ),
            family=socket.AF_INET,
            # See the note in GeckoAsyncLocator.discover - Windows needs the
            # socket bound before it can start an overlapped receive.
            local_addr=("0.0.0.0", 0),  # noqa: S104
        )
        assert isinstance(_protocol, GeckoAsyncUdpProtocol)  # noqa: S101
        self._protocol = _protocol
        await config_sleep(
            GeckoConstants.CONNECTION_STEP_PAUSE_IN_SECONDS,
            "Async spa connect - after protocol creation",
        )

        await self._connect_install_task_handlers()

        if not await self._connect_get_version():
            return

        get_channel_handler = await self._protocol.get(self._get_channel_handler_func)
        if get_channel_handler is None:
            _LOGGER.error("Cannot get channel, protocol retry time exceeded")
            await self._event_handler(
                GeckoSpaEvent.CONNECTION_PROTOCOL_RETRY_TIME_EXCEEDED
            )
            return

        self.channel = get_channel_handler.channel
        self.signal = get_channel_handler.signal_strength
        _LOGGER.debug("Got channel %s/%s, now get config", self.channel, self.signal)
        await self._event_handler(
            GeckoSpaEvent.CONNECTION_GOT_CHANNEL,
            channel=self.channel,
            signal=self.signal,
        )
        await config_sleep(
            GeckoConstants.CONNECTION_STEP_PAUSE_IN_SECONDS,
            "Async spa connect - after channel",
        )

        config_file_handler = await self._protocol.get(
            self._get_config_file_handler_func,
            None,
            4,
        )
        if config_file_handler is None:
            _LOGGER.error("Cannot get file, protocol retry time exceeded")
            await self._event_handler(
                GeckoSpaEvent.CONNECTION_PROTOCOL_RETRY_TIME_EXCEEDED
            )
            return

        # Stash the config and log structure declarations
        self.config_version = config_file_handler.config_version
        self.log_version = config_file_handler.log_version
        plateform_key = config_file_handler.plateform_key.lower()

        _LOGGER.debug(
            "Got %s config version %s and log version %s, check if we can support this",
            plateform_key,
            self.config_version,
            self.log_version,
        )
        await self._event_handler(
            GeckoSpaEvent.CONNECTION_GOT_CONFIG_FILES,
            plateform_key=plateform_key,
            config_version=self.config_version,
            log_version=self.log_version,
        )
        await config_sleep(
            GeckoConstants.CONNECTION_STEP_PAUSE_IN_SECONDS,
            "Async spa connect - after files",
        )

        await self._event_handler(GeckoSpaEvent.CONNECTION_INITIAL_DATA_BLOCK_REQUEST)
        await config_sleep(
            GeckoConstants.CONNECTION_STEP_PAUSE_IN_SECONDS,
            "Async spa connect - after initial block request",
        )

        if not await self.struct.get(
            self._protocol,
            lambda: GeckoStatusBlockProtocolHandler.full_request(
                self._protocol.get_and_increment_sequence_counter(),
                parms=self.sendparms,
            ),
            5,
        ):
            _LOGGER.error("Cannot get full struct, protocol retry time exceeded")
            await self._event_handler(
                GeckoSpaEvent.CONNECTION_PROTOCOL_RETRY_TIME_EXCEEDED
            )

            return

        self._last_data_at = datetime.now(tz=UTC)

        if not await self._connect_load_pack(plateform_key):
            return

        await self.struct.check_for_accessories()

        _LOGGER.debug("Status block was completed, so spa can be connected")

        self.struct.build_accessors()

        self.pack = self.accessors[GeckoConstants.KEY_PACK_TYPE].value
        if GeckoConstants.KEY_PACK_CORE_ID in self.accessors:
            self.version = (
                f"{self.accessors[GeckoConstants.KEY_PACK_CORE_ID].value}"
                f" v{self.accessors[GeckoConstants.KEY_PACK_CORE_REV].value}"
                f".{self.accessors[GeckoConstants.KEY_PACK_CORE_REL].value}"
            )
        else:
            self.version = (
                f"{self.accessors[GeckoConstants.KEY_PACK_CONFIG_ID].value}"
                f"v{self.accessors[GeckoConstants.KEY_PACK_CONFIG_REV].value}"
                f".{self.accessors[GeckoConstants.KEY_PACK_CONFIG_REL].value}"
            )

        if GeckoConstants.KEY_CONFIG_NUMBER in self.accessors:
            self.config_number = self.accessors[GeckoConstants.KEY_CONFIG_NUMBER].value

        self._connect_listen_too_critical_changes()

        self._is_connected = True
        self._needs_reload = False
        await self._event_handler(GeckoSpaEvent.CONNECTION_SPA_COMPLETE)
        _LOGGER.debug("Spa connected")

    async def _connect_install_task_handlers(self) -> None:
        if self._protocol is None:
            return

        self._taskman.add_task(
            GeckoUnhandledProtocolHandler().consume(self._protocol),
            "Unhandled packet",
            "SPA",
        )
        self._taskman.add_task(
            GeckoPacketProtocolHandler(async_on_handled=self._async_on_packet).consume(
                self._protocol
            ),
            "Packet handler",
            "SPA",
        )
        self._taskman.add_task(
            GeckoAsyncPartialStatusBlockProtocolHandler(
                self._protocol, async_on_handled=self._async_on_partial_status_update
            ).consume(self._protocol),
            "Partial status block handler",
            "SPA",
        )
        self._taskman.add_task(
            GeckoRFErrProtocolHandler(async_on_handled=self._async_on_rferr).consume(
                self._protocol
            ),
            "RFErr handler",
            "SPA",
        )
        self._taskman.add_task(
            GeckoWatercareErrorHandler(async_on_handled=self._async_on_wcerr).consume(
                self._protocol
            ),
            "WCErr handler",
            "SPA",
        )
        self._taskman.add_task(self._ping_loop(), "Ping loop", "SPA")
        self._taskman.add_task(self._refresh_loop(), "Refresh loop", "SPA")
        self._taskman.add_task(self._resync_loop(), "Resync loop", "SPA")
        await config_sleep(
            GeckoConstants.CONNECTION_STEP_PAUSE_IN_SECONDS,
            "Async spa connect - before version ",
        )

    async def _connect_get_version(self) -> bool:
        version_handler = await self._protocol.get(self._get_version_handler_func)
        if version_handler is None:
            _LOGGER.error("Cannot get version, protocol retry time exceeded")
            await self._event_handler(
                GeckoSpaEvent.CONNECTION_PROTOCOL_RETRY_TIME_EXCEEDED
            )
            return False

        self.intouch_version_en = (
            f"{version_handler.en_build}"
            f" v{version_handler.en_major}.{version_handler.en_minor}"
        )
        self.intouch_version_co = (
            f"{version_handler.co_build}"
            f" v{version_handler.co_major}.{version_handler.co_minor}"
        )
        _LOGGER.debug(
            "Got in.touch2 firmware version EN(Home) %s/CO(Spa) %s, now get channel",
            self.intouch_version_en,
            self.intouch_version_co,
        )
        await self._event_handler(
            GeckoSpaEvent.CONNECTION_GOT_FIRMWARE_VERSION,
            intouch_version_en=self.intouch_version_en,
            intouch_version_co=self.intouch_version_co,
        )
        await config_sleep(
            GeckoConstants.CONNECTION_STEP_PAUSE_IN_SECONDS,
            "Async spa connect - After version",
        )

        return True

    async def _connect_load_pack(self, plateform_key: str) -> bool:
        try:
            await self.struct.load_pack_class(plateform_key)
        except ModuleNotFoundError as ex:
            _LOGGER.exception("Cannot load pack %s", plateform_key)
            await self._event_handler(
                GeckoSpaEvent.CONNECTION_CANNOT_FIND_SPA_PACK, exception=ex.args
            )
            return False

        try:
            await self.struct.load_config_module(self.config_version)
        except ModuleNotFoundError as ex:
            _LOGGER.exception("Cannot load config %d", self.config_version)
            await self._event_handler(
                GeckoSpaEvent.CONNECTION_CANNOT_FIND_CONFIG_VERSION, exception=ex.args
            )
            return False

        try:
            await self.struct.load_log_module(self.log_version)
        except ModuleNotFoundError as ex:
            _LOGGER.exception("Cannot load log %d", self.log_version)
            await self._event_handler(
                GeckoSpaEvent.CONNECTION_CANNOT_FIND_LOG_VERSION, exception=ex.args
            )
            return False

        self.pack_type = self.struct.pack_class.plateform_type
        _LOGGER.debug(
            "Got spa configuration Type %s - CFG %s/LOG %s, now ask for initial "
            "status block",
            self.pack_type,
            self.config_version,
            self.log_version,
        )
        return True

    def _connect_listen_too_critical_changes(self) -> None:
        # Listen to critical data changes for reload
        if "PackType" in self.accessors:
            self.accessors["PackType"].watch(self._on_critical_info_changed)
        if "PackConfID" in self.accessors:
            self.accessors["PackConfID"].watch(self._on_critical_info_changed)
        if "PackConfigLib" in self.accessors:
            self.accessors["PackConfigLib"].watch(self._on_critical_info_changed)
        if "PackStatusLib" in self.accessors:
            self.accessors["PackStatusLib"].watch(self._on_critical_info_changed)
        for output in self.struct.all_outputs:
            self.accessors[output].watch(self._on_critical_info_changed)
        if "InMix-PackType" in self.accessors:
            self.accessors["InMix-PackType"].watch(self._on_critical_info_changed)
        if "InMix-NumberOfZones" in self.accessors:
            self.accessors["InMix-NumberOfZones"].watch(self._on_critical_info_changed)

    async def connect(self) -> None:
        """Wrap the connection with exception safety."""
        try:
            await self._connect()
        except Exception:
            _LOGGER.exception("Exception during spa connection")
            raise

    async def disconnect(self) -> None:
        """Disconnect the spa from the async protocol."""
        self._is_connected = False
        await self._event_handler(GeckoSpaEvent.RUNNING_SPA_DISCONNECTED)
        self.struct.reset()
        self._taskman.cancel_key_tasks("SPA")
        if self._protocol is not None:
            self._protocol.disconnect()
            self._protocol = None
        self._transport = None
        self.unwatch_all()
        self._needs_reload = False

    def _on_critical_info_changed(
        self, _sender: Any, _old_value: Any, _new_value: Any
    ) -> None:
        self._needs_reload = True
        release_config_change_waiters()

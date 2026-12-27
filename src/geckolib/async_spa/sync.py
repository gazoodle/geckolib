"""GeckoAsyncSpa: sync."""

import asyncio
import logging
import time
from datetime import UTC, datetime

from geckolib.config import GeckoConfig, config_sleep
from geckolib.driver import (
    GeckoAsyncPartialStatusBlockProtocolHandler,
    GeckoPacketProtocolHandler,
    GeckoPingProtocolHandler,
    GeckoStatusBlockProtocolHandler,
)
from geckolib.spa_events import GeckoSpaEvent

from .commands import GeckoAsyncSpaCommands

_LOGGER = logging.getLogger(__name__)


class GeckoAsyncSpaSync(GeckoAsyncSpaCommands):
    """The loops that keep the local copy of the spa in step with it."""

    async def _async_on_packet(
        self, handler: GeckoPacketProtocolHandler, _sender: tuple
    ) -> None:
        if handler.parms == self.sendparms:
            assert self._protocol is not None  # noqa: S101
            assert handler.packet_content is not None  # noqa: S101
            self._protocol.datagram_received(handler.packet_content, handler.parms)
        else:
            _LOGGER.warning(
                "Dropping packet from %s because it didn't match %s",
                handler.parms,
                self.sendparms,
            )

    async def _ping_loop(self) -> None:
        _LOGGER.debug("Ping loop started")

        self._last_ping = time.monotonic()

        try:
            while self.isopen:
                assert self._protocol is not None  # noqa: S101
                ping_handler = await self._protocol.get(
                    lambda: GeckoPingProtocolHandler.request(parms=self.sendparms)
                )

                if ping_handler is not None:
                    self._last_ping = time.monotonic()
                    self._last_ping_at = datetime.now(tz=UTC)
                    self._on_change()
                    await self._event_handler(
                        GeckoSpaEvent.RUNNING_PING_RECEIVED,
                        last_ping_at=self._last_ping_at,
                    )
                else:
                    await self._event_handler(
                        GeckoSpaEvent.RUNNING_PING_MISSED,
                        last_ping_at=self._last_ping_at,
                    )
                    if (
                        time.monotonic() - self._last_ping
                        > GeckoConfig.PING_DEVICE_NOT_RESPONDING_TIMEOUT_IN_SECONDS
                    ):
                        await self._event_handler(
                            GeckoSpaEvent.RUNNING_PING_NO_RESPONSE,
                            last_ping_at=self._last_ping_at,
                        )

                # Ping every couple of seconds until we have had a response
                await config_sleep(
                    2
                    if self._last_ping_at is None
                    else GeckoConfig.PING_FREQUENCY_IN_SECONDS,
                    "Async spa ping loop",
                )

        except asyncio.CancelledError:
            _LOGGER.debug("Ping loop cancelled")
            raise

        except:
            _LOGGER.exception("Exception in ping loop")
            raise

        finally:
            _LOGGER.debug("Ping loop finished")

    def _get_status_block_handler_func(self) -> GeckoStatusBlockProtocolHandler:
        assert self._protocol is not None  # noqa: S101
        assert self.struct.log_class is not None  # noqa: S101
        return GeckoStatusBlockProtocolHandler.request(
            self._protocol.get_and_increment_sequence_counter(),
            self.struct.log_class.begin,
            self.struct.log_class.end,
            parms=self.sendparms,
        )

    async def _refresh_loop(self) -> None:
        """
        Refresh Loop.

        The refresh loop is simply to ensure that our understanding
        of the live parts of the spastruct are always up-to-date. We
        shouldn't need to do this, but this is belt and braces stuff
        """
        try:
            _LOGGER.debug("Refresh loop started")
            while self.isopen:
                time_to_doit = await config_sleep(
                    GeckoConfig.SPA_PACK_REFRESH_FREQUENCY_IN_SECONDS,
                    "Async spa refresh handler ",
                )
                if self._needs_reload:
                    await self._event_handler(GeckoSpaEvent.RUNNING_SPA_NEEDS_RELOAD)
                    continue
                if not self.is_connected:
                    continue
                if not self.is_responding_to_pings:
                    continue
                if not time_to_doit:
                    continue

                assert self._protocol is not None  # noqa: S101
                get_channel_handler = await self._protocol.get(
                    self._get_channel_handler_func
                )
                if get_channel_handler is None:
                    _LOGGER.error("Cannot get channel, protocol retry time exceeded")
                    await self._event_handler(
                        GeckoSpaEvent.CONNECTION_PROTOCOL_RETRY_TIME_EXCEEDED
                    )
                    continue

                self.channel = get_channel_handler.channel
                self.signal = get_channel_handler.signal_strength
                _LOGGER.debug("Refresh channel %s/%s", self.channel, self.signal)
                await self._event_handler(GeckoSpaEvent.RUNNING_SPA_PACK_REFRESHED)

        except asyncio.CancelledError:
            _LOGGER.debug("Refresh loop cancelled")
            raise

        except Exception:
            _LOGGER.exception("Refresh loop caught exception")
            raise

    async def _resync_loop(self) -> None:
        """
        Resync Loop.

        Periodically re-read the live part of the status block as a safety
        net underneath the STATP push stream. The in.touch2 module can
        silently drop this client's push subscription while still answering
        pings, which otherwise leaves stale data in place indefinitely.
        """
        try:
            _LOGGER.debug("Resync loop started")
            while self.isopen:
                deadline = (
                    time.monotonic()
                    + GeckoConfig.SPA_STATUS_RESYNC_FREQUENCY_IN_SECONDS
                )
                # Absolute deadline; config-change wakeups (issued on every
                # device toggle) must not postpone the safety net
                while (remaining := deadline - time.monotonic()) > 0:
                    await config_sleep(remaining, "Async spa resync loop")
                if not self.is_connected:
                    continue
                if self._needs_reload:
                    continue
                if not self.is_responding_to_pings:
                    continue
                await self.async_resync()

        except asyncio.CancelledError:
            _LOGGER.debug("Resync loop cancelled")
            raise

        except Exception:
            _LOGGER.exception("Resync loop caught exception")
            raise

    STALE_RESYNCS_BEFORE_RECONNECT = 2

    """Consecutive stale resyncs required before escalating to a reconnect.

    A status block read re-arms the module's push registry by itself
    (verified on live hardware 2026-07-27: after a resync pulled changed
    data during a dead window, the next spa-side change arrived via
    autonomous STATP with no reconnect), so the first detection needs no
    action beyond the read that made it. Repeated stale resyncs mean the
    re-arm is not taking - a genuinely wedged module - and only then is
    the expensive reconnect justified."""

    async def async_resync(self, *, escalate: bool = True) -> bool:
        """
        Re-read the live status block now, returning True on success.

        Changed values propagate to watchers through the normal accessor
        change notifications; an identical block produces no notifications
        at all.

        If the block content changed while no STATP push had arrived, the
        module had silently dropped this client's push subscription; the
        read itself re-arms it. When escalate is True and this happens on
        STALE_RESYNCS_BEFORE_RECONNECT consecutive resyncs (the re-arm is
        not working), RUNNING_SPA_STALE_SUBSCRIPTION is raised so the
        manager can recover by reconnecting; when escalate is False
        (diagnostic use) this only logs and counts.
        """
        if not self.is_connected:
            _LOGGER.warning("Cannot resync status block when spa not connected")
            return False
        assert self._protocol is not None  # noqa: S101
        assert self.struct.log_class is not None  # noqa: S101

        log_begin: int = self.struct.log_class.begin
        log_end: int = self.struct.log_class.end
        before = self.struct.status_block[log_begin:log_end]
        statp_before = self._last_statp_monotonic

        if not await self.struct.get(
            self._protocol,
            self._get_status_block_handler_func,
            5,
        ):
            _LOGGER.warning("Cannot resync status block, protocol retry time exceeded")
            await self._event_handler(GeckoSpaEvent.ERROR_PROTOCOL_RETRY_TIME_EXCEEDED)
            return False

        self._last_data_at = datetime.now(tz=UTC)
        self._on_change()

        after = self.struct.status_block[log_begin:log_end]
        if after != before and statp_before == self._last_statp_monotonic:
            self._consecutive_stale_resyncs += 1
            _LOGGER.warning(
                "Status block resync found changed data but no partial status "
                "update had arrived (consecutive detection %d); the module had "
                "silently dropped our push subscription - this read re-arms it",
                self._consecutive_stale_resyncs,
            )
            if (
                escalate
                and self._consecutive_stale_resyncs
                >= self.STALE_RESYNCS_BEFORE_RECONNECT
            ):
                await self._event_handler(GeckoSpaEvent.RUNNING_SPA_STALE_SUBSCRIPTION)
        return True

    async def _async_on_partial_status_update(
        self,
        handler: GeckoAsyncPartialStatusBlockProtocolHandler,
        _sender: tuple,
    ) -> None:
        self._last_statp_at = datetime.now(tz=UTC)
        self._last_statp_monotonic = time.monotonic()
        self._last_data_at = self._last_statp_at
        # Push traffic proves the subscription is alive (again)
        self._consecutive_stale_resyncs = 0
        self._on_change()
        updates = []
        for change in handler.changes:
            self.struct.replace_status_block_segment(change[0], change[1])
            try:
                name = next(
                    k
                    for k in self.struct.accessors
                    if self.struct.accessors[k].pos == change[0]
                )
                value = self.struct.accessors[name].value
                _LOGGER.debug("%s: %s", name, value)
                updates.append([name, value])
            except (IndexError, StopIteration):
                updates.append([change[0], change[1]])
        await self._event_handler(
            GeckoSpaEvent.RUNNING_SPA_PACK_UPDATED,
            updates=updates,
        )

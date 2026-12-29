"""GeckoAsyncSpa: commands."""

import asyncio
import logging
from collections.abc import Callable
from typing import Any

from geckolib.config import GeckoConfig
from geckolib.driver import (
    GeckoAddWatercareScheduleProtocolHandler,
    GeckoChangeChannelProtocolHandler,
    GeckoDeleteWatercareScheduleProtocolHandler,
    GeckoGetChannelProtocolHandler,
    GeckoGetWatercareModeProtocolHandler,
    GeckoGetWatercareScheduleListProtocolHandler,
    GeckoModifyWatercareScheduleProtocolHandler,
    GeckoPackCommandProtocolHandler,
    GeckoRemindersProtocolHandler,
    GeckoWatercareErrorHandler,
    GeckoWatercareSchedule,
)
from geckolib.driver.protocol.reminders import GeckoReminderType
from geckolib.driver.protocol.watercare import GeckoSetWatercareModeProtocolHandler
from geckolib.spa_events import GeckoSpaEvent

from .core import GeckoAsyncSpaCore

_LOGGER = logging.getLogger(__name__)


class GeckoAsyncSpaCommands(GeckoAsyncSpaCore):
    """The commands a connected spa accepts."""

    def _get_channel_handler_func(self) -> GeckoGetChannelProtocolHandler:
        assert self._protocol is not None  # noqa: S101
        return GeckoGetChannelProtocolHandler.request(
            self._protocol.get_and_increment_sequence_counter(),
            parms=self.sendparms,
        )

    async def async_press(self, keypad: int) -> None:
        """Simulate a button press async."""
        try:
            assert self._protocol is not None  # noqa: S101
            if not self.is_connected:
                _LOGGER.warning("Cannot press keypad when spa not connected")
                return
            if not self.is_responding_to_pings:
                _LOGGER.debug("Cannot press keypad when spa not responding to pings")
                return
            _LOGGER.info("Async press of key %d", keypad)

            pack_command_handler = await self._protocol.get(
                lambda: GeckoPackCommandProtocolHandler.keypress(
                    self._protocol.get_and_increment_sequence_counter(command=True),
                    self.pack_type,
                    keypad,
                    parms=self.sendparms,
                ),
                None,
                1,
            )

            if pack_command_handler is None:
                _LOGGER.error("Cannot press keypad, protocol retry time exceeded")
                await self._event_handler(
                    GeckoSpaEvent.ERROR_PROTOCOL_RETRY_TIME_EXCEEDED
                )
        except asyncio.CancelledError:
            _LOGGER.debug("Async press cancelled")
            raise
        except Exception:
            _LOGGER.exception("Async press caught exception")
            raise

    def _get_watercare_handler_func(self) -> GeckoGetWatercareModeProtocolHandler:
        assert self._protocol is not None  # noqa: S101
        return GeckoGetWatercareModeProtocolHandler.get(
            self._protocol.get_and_increment_sequence_counter(),
            parms=self.sendparms,
        )

    async def _async_on_wcerr(
        self, _handler: GeckoWatercareErrorHandler, _sender: tuple
    ) -> None:
        await self._event_handler(GeckoSpaEvent.RUNNING_SPA_WATER_CARE_ERROR)

    async def async_get_watercare_mode(self) -> int | None:
        """Get the watercare mode. Returns None if it could not be retrieved."""
        if not self.is_connected:
            _LOGGER.warning("Cannot get watercare when spa not connected")
            return None
        if not self.is_responding_to_pings:
            _LOGGER.debug("Cannot get watercare when spa not responding to pings")
            return None
        assert self._protocol is not None  # noqa: S101
        get_watercare_handler = await self._protocol.get(
            self._get_watercare_handler_func
        )

        if get_watercare_handler is None:
            # A missing answer isn't a lost connection. The ping loop already
            # notices a spa that has really gone.
            _LOGGER.warning("The spa did not send its watercare mode")
            return None

        return get_watercare_handler.mode

    async def async_set_watercare_mode(self, new_mode: int) -> None:
        """Set the watercare more."""
        if not self.is_connected:
            _LOGGER.warning("Cannot set watercare when spa not connected")
            return
        if not self.is_responding_to_pings:
            _LOGGER.debug("Cannot set watercare when spa not responding to pings")
            return
        assert self._protocol is not None  # noqa: S101
        set_watercare_handler = await self._protocol.get(
            lambda: GeckoSetWatercareModeProtocolHandler.set(
                self._protocol.get_and_increment_sequence_counter(),
                new_mode,
                parms=self.sendparms,
            )
        )
        if set_watercare_handler is None:
            _LOGGER.error("Cannot set watercare mode, protocol retry time exceeded")
            await self._event_handler(GeckoSpaEvent.ERROR_PROTOCOL_RETRY_TIME_EXCEEDED)
        else:
            _LOGGER.debug("Spa responded with %d", set_watercare_handler.mode)

    async def async_get_watercare_schedules(
        self,
    ) -> list[GeckoWatercareSchedule] | None:
        """
        Get all the watercare schedules for all the watercare modes.

        Returns None if they could not be retrieved.
        """
        if not self.is_connected:
            _LOGGER.warning("Cannot get watercare schedules when spa not connected")
            return None
        if not self.is_responding_to_pings:
            _LOGGER.debug("Cannot get watercare schedules when spa not responding")
            return None
        assert self._protocol is not None  # noqa: S101
        # The list comes in several packets. Keep the ones that arrived when the
        # request is repeated, as on a poor link an answer is rarely complete.
        fragments: dict[int, tuple[int, list[GeckoWatercareSchedule]]] = {}
        handler = await self._protocol.get(
            lambda: GeckoGetWatercareScheduleListProtocolHandler.get(
                self._protocol.get_and_increment_sequence_counter(),
                fragments=fragments,
                parms=self.sendparms,
            )
        )
        if handler is None:
            # Not every in.touch2 has been seen to answer this request, so a
            # missing answer must not count as a lost connection. The ping loop
            # already notices a spa that has really gone.
            _LOGGER.warning("The spa did not send its watercare schedules")
            return None
        return handler.schedules

    async def _async_change_watercare_schedule(
        self, what: str, create: Callable[[int], Any]
    ) -> bool:
        """
        Send a schedule change once and wait for the spa to acknowledge it.

        Returns False if no acknowledgement arrived. The change may still have
        been made, so the caller must read the schedules again to find out.
        """
        if not self.is_connected:
            _LOGGER.warning("Cannot %s watercare schedule when spa not connected", what)
            return False
        if not self.is_responding_to_pings:
            _LOGGER.debug("Cannot %s watercare schedule when spa not responding", what)
            return False
        assert self._protocol is not None  # noqa: S101

        # Schedules are numbered by position, so a change must never be sent
        # twice: if only the acknowledgement was lost, a second delete removes
        # the next schedule and a second add makes a duplicate. Waiting the whole
        # protocol timeout for the one packet leaves no time for a re-send.
        handler = await self._protocol.get(
            lambda: create(self._protocol.get_and_increment_sequence_counter()),
            None,
            GeckoConfig.PROTOCOL_TIMEOUT_IN_SECONDS,
        )

        if handler is None:
            # The spa refusing a schedule is not a lost connection, so no error
            # event: the ping loop already notices a spa that has really gone.
            _LOGGER.warning("The spa did not acknowledge the %s of a schedule", what)
            return False
        return True

    async def async_add_watercare_schedule(
        self, schedule: GeckoWatercareSchedule
    ) -> bool:
        """
        Add a watercare schedule.

        Returns True if the spa acknowledged it. Raises ValueError if the times
        are not on the hour or the half hour.
        """
        schedule.check_can_be_set()
        return await self._async_change_watercare_schedule(
            "add",
            lambda seq: GeckoAddWatercareScheduleProtocolHandler.add(
                seq, schedule, parms=self.sendparms
            ),
        )

    async def async_modify_watercare_schedule(
        self, schedule: GeckoWatercareSchedule
    ) -> bool:
        """
        Modify a watercare schedule.

        The schedule to change is identified by its mode, type and number.
        Returns True if the spa acknowledged it. Raises ValueError if the times
        are not on the hour or the half hour.
        """
        schedule.check_can_be_set()
        return await self._async_change_watercare_schedule(
            "modify",
            lambda seq: GeckoModifyWatercareScheduleProtocolHandler.modify(
                seq, schedule, parms=self.sendparms
            ),
        )

    async def async_delete_watercare_schedule(
        self, schedule: GeckoWatercareSchedule
    ) -> bool:
        """
        Delete a watercare schedule.

        The schedule to delete is identified by its mode, type and number.
        Returns True if the spa acknowledged it.
        """
        return await self._async_change_watercare_schedule(
            "delete",
            lambda seq: GeckoDeleteWatercareScheduleProtocolHandler.delete(
                seq, schedule, parms=self.sendparms
            ),
        )

    async def async_set_channel(self, channel: int) -> bool:
        """
        Ask the in.touch2 module to move to a different radio channel.

        Returns True if the module acknowledged the change. Note the module may
        be unreachable for a little while afterwards as it retunes.
        """
        if not self.is_connected:
            _LOGGER.warning("Cannot change channel when spa not connected")
            return False
        assert self._protocol is not None  # noqa: S101
        handler = await self._protocol.get(
            lambda: GeckoChangeChannelProtocolHandler.change(
                self._protocol.get_and_increment_sequence_counter(),
                channel,
                parms=self.sendparms,
            )
        )
        if handler is None:
            _LOGGER.error("Cannot change channel, protocol retry time exceeded")
            await self._event_handler(GeckoSpaEvent.ERROR_PROTOCOL_RETRY_TIME_EXCEEDED)
            return False
        # Don't wait for the next refresh to tell everyone about the new channel
        self.channel = channel
        await self._event_handler(GeckoSpaEvent.RUNNING_SPA_PACK_REFRESHED)
        return True

    def _get_reminders_handler_func(self) -> GeckoRemindersProtocolHandler:
        assert self._protocol is not None  # noqa: S101
        return GeckoRemindersProtocolHandler.request(
            self._protocol.get_and_increment_sequence_counter(),
            parms=self.sendparms,
        )

    async def async_get_reminders(self) -> list[tuple] | None:
        """Get the reminders. Returns None if they could not be retrieved."""
        if not self.is_connected:
            _LOGGER.warning("Cannot get reminders when spa not connected")
            return None
        if not self.is_responding_to_pings:
            _LOGGER.debug("Cannot get reminders when spa not responding to pings")
            return None

        assert self._protocol is not None  # noqa: S101
        get_reminders_handler = await self._protocol.get(
            self._get_reminders_handler_func
        )

        if get_reminders_handler is None:
            # A missing answer isn't a lost connection. The ping loop already
            # notices a spa that has really gone.
            _LOGGER.warning("The spa did not send its reminders")
            return None

        return get_reminders_handler.reminders

    async def async_set_reminders(
        self, reminders: list[tuple[GeckoReminderType, int]]
    ) -> None:
        """Set the reminders."""
        if not self.is_connected:
            _LOGGER.warning("Cannot set reminders when spa not connected")
            return
        if not self.is_responding_to_pings:
            _LOGGER.debug("Cannot set reminders when spa not responding to pings")
            return
        assert self._protocol is not None  # noqa: S101
        set_reminders_handler = await self._protocol.get(
            lambda: GeckoRemindersProtocolHandler.set(
                self._protocol.get_and_increment_sequence_counter(),
                reminders,
                parms=self.sendparms,
            )
        )

        if set_reminders_handler is None:
            _LOGGER.error("Cannot set reminders, protocol retry time exceeded")
            await self._event_handler(GeckoSpaEvent.ERROR_PROTOCOL_RETRY_TIME_EXCEEDED)

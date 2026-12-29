"""Unit tests for reading and changing watercare schedules on a spa."""  # noqa: INP001

import asyncio
import dataclasses
import time
from typing import Any
from unittest import IsolatedAsyncioTestCase, main
from unittest.mock import AsyncMock, Mock, patch

import pytest
from context import (
    GeckoAsyncSpa,
    GeckoAsyncSpaDescriptor,
    GeckoConfig,
    GeckoReminderType,
    GeckoSpaEvent,
    GeckoWatercareSchedule,
    GeckoWatercareScheduleType,
)

from geckolib.automation.async_facade import GeckoAsyncFacade
from geckolib.automation.reminders import GeckoReminders
from geckolib.automation.watercare import GeckoWaterCare
from geckolib.driver import GeckoAsyncUdpProtocol
from geckolib.driver.async_peekablequeue import AsyncPeekableQueue

SCHEDULE = GeckoWatercareSchedule(
    1, GeckoWatercareScheduleType.FILTRATION, 1, 0, 6, 9, 0, 12, 0
)


class SilentQueue:
    """A receive queue that nothing ever arrives on."""

    async def wait(self) -> None:
        await asyncio.Event().wait()


class SilentProtocol:
    """The real request loop, in front of a spa that never answers."""

    get = GeckoAsyncUdpProtocol.get

    def __init__(self) -> None:
        """Initialize with nothing sent yet."""
        self.lock = asyncio.Lock()
        self.queue = SilentQueue()
        self.sent: list[Any] = []

    def queue_send(self, request: Any, _destination: Any) -> None:
        self.sent.append(request)

    def get_and_increment_sequence_counter(self) -> int:
        return len(self.sent) + 1


class LossyProtocol(SilentProtocol):
    """The real request loop, in front of a spa whose packets can get lost."""

    def __init__(self, answers: list[list[bytes]]) -> None:
        """Initialize with the packets that arrive for each request in turn."""
        super().__init__()
        self.queue = AsyncPeekableQueue()
        self.answers = answers

    def queue_send(self, request: Any, destination: Any) -> None:
        super().queue_send(request, destination)
        if self.answers:
            for packet in self.answers.pop(0):
                self.queue.push((packet, ("127.0.0.1", 10022)))


class SilentSpa:
    """A connected GeckoAsyncSpa whose spa has stopped answering requests."""

    def __init__(self) -> None:
        """Initialize a spa that looks connected and has just been pinged."""
        self.events: list[GeckoSpaEvent] = []
        descriptor = GeckoAsyncSpaDescriptor(b"TestID", "Test Name", (1, 2))
        self.spa = GeckoAsyncSpa(b"CLIENT", descriptor, None, self._on_event)
        self.protocol = SilentProtocol()
        self.spa._is_connected = True
        self.spa._last_ping = time.monotonic()
        self.spa._protocol = self.protocol

    async def _on_event(self, event: GeckoSpaEvent, **_kwargs: Any) -> None:
        self.events.append(event)


class TestUnansweredScheduleRequests(IsolatedAsyncioTestCase):
    """A spa that says nothing about schedules is still a connected spa."""

    async def test_change_is_sent_once_and_is_not_a_connection_error(self) -> None:
        # Long enough for the request loop's usual pause between retries
        # (0.4s) to have sent the delete again, were it allowed to.
        silent = SilentSpa()
        with (
            patch.object(GeckoConfig, "PROTOCOL_TIMEOUT_IN_SECONDS", 0.9),
            self.assertLogs(level="WARNING"),
        ):
            deleted = await silent.spa.async_delete_watercare_schedule(SCHEDULE)

        self.assertFalse(deleted)
        self.assertEqual(len(silent.protocol.sent), 1)
        self.assertEqual(silent.events, [])

    async def test_unanswered_read_is_not_a_connection_error(self) -> None:
        silent = SilentSpa()
        with (
            patch.object(GeckoConfig, "PROTOCOL_TIMEOUT_IN_SECONDS", 0.05),
            self.assertLogs(level="WARNING"),
        ):
            schedules = await silent.spa.async_get_watercare_schedules()

        self.assertIsNone(schedules)
        self.assertEqual(silent.events, [])

    async def test_unanswered_reminders_read_is_not_a_connection_error(self) -> None:
        silent = SilentSpa()
        with (
            patch.object(GeckoConfig, "PROTOCOL_TIMEOUT_IN_SECONDS", 0.05),
            self.assertLogs(level="WARNING"),
        ):
            reminders = await silent.spa.async_get_reminders()

        self.assertIsNone(reminders)
        self.assertEqual(silent.events, [])

    async def test_unanswered_mode_read_is_not_a_connection_error(self) -> None:
        silent = SilentSpa()
        with (
            patch.object(GeckoConfig, "PROTOCOL_TIMEOUT_IN_SECONDS", 0.05),
            self.assertLogs(level="WARNING"),
        ):
            mode = await silent.spa.async_get_watercare_mode()

        self.assertIsNone(mode)
        self.assertEqual(silent.events, [])

    async def test_mode_is_unknown_when_not_connected(self) -> None:
        # Zero would be a real mode, "Away From Home"
        silent = SilentSpa()
        silent.spa._is_connected = False
        with self.assertLogs(level="WARNING"):
            self.assertIsNone(await silent.spa.async_get_watercare_mode())

    async def test_mode_is_unknown_when_not_responding_to_pings(self) -> None:
        silent = SilentSpa()
        silent.spa._last_ping = None
        self.assertIsNone(await silent.spa.async_get_watercare_mode())


class TestFacadeKeepsWhatItKnows(IsolatedAsyncioTestCase):
    """A read that got no answer must not replace what was read before."""

    async def _run_one_update(self, facade: Mock) -> None:
        with (
            patch(
                "geckolib.automation.async_facade.config_sleep",
                side_effect=asyncio.CancelledError,
            ),
            pytest.raises(asyncio.CancelledError),
        ):
            await GeckoAsyncFacade._facade_update(facade)

    def _facade(self, mode: int | None, reminders: list[tuple] | None) -> Mock:
        facade = Mock()
        facade._spa = facade.spa
        facade._spa.is_responding_to_pings = True
        facade._spa.async_get_watercare_mode = AsyncMock(return_value=mode)
        facade._spa.async_get_reminders = AsyncMock(return_value=reminders)
        facade._water_care = GeckoWaterCare(facade)
        facade._water_care.async_refresh_schedules = AsyncMock()
        facade._water_care.active_mode = 2
        facade._reminders_manager = GeckoReminders(facade)
        facade._reminders_manager.change_reminders(
            [(GeckoReminderType.CLEAN_FILTER, 9)]
        )
        return facade

    async def test_unanswered_reads_change_nothing(self) -> None:
        facade = self._facade(None, None)
        await self._run_one_update(facade)

        self.assertEqual(facade._water_care.mode, 2)
        self.assertEqual([r.days for r in facade._reminders_manager.reminders], [9])

    async def test_answers_are_used(self) -> None:
        facade = self._facade(3, [(GeckoReminderType.CLEAN_FILTER, 8)])
        await self._run_one_update(facade)

        self.assertEqual(facade._water_care.mode, 3)
        self.assertEqual([r.days for r in facade._reminders_manager.reminders], [8])


class TestScheduleListWithPacketLoss(IsolatedAsyncioTestCase):
    """The list arrives in several packets, and each of them can get lost."""

    FIRST = b"WCREQ\x00\x01\x00\x01\x00\x00\x06\x00\x00\x00\x00"
    MIDDLE = b"WCREQ\x01\x02\x01\x02\x00\x00\x06\x17\x1e\x02\x1e"
    LAST = b"WCREQ\x02\x00\x02\x02\x00\x00\x06\x14\x00\x16\x00"

    async def _read(self, answers: list[list[bytes]]) -> tuple[list[int] | None, int]:
        silent = SilentSpa()
        protocol = LossyProtocol(answers)
        silent.spa._protocol = protocol
        with patch.object(GeckoConfig, "PROTOCOL_TIMEOUT_IN_SECONDS", 1.5):
            schedules = await silent.spa.async_get_watercare_schedules()
        if schedules is None:
            return None, len(protocol.sent)
        return [schedule.mode for schedule in schedules], len(protocol.sent)

    async def test_complete_answer_needs_one_request(self) -> None:
        modes, sent = await self._read([[self.FIRST, self.MIDDLE, self.LAST]])
        self.assertEqual((modes, sent), ([0, 1, 2], 1))

    async def test_packets_of_a_retry_fill_the_gaps(self) -> None:
        # A different packet is lost each time, so no answer is ever complete
        modes, sent = await self._read(
            [[self.FIRST, self.LAST], [self.MIDDLE, self.LAST]]
        )
        self.assertEqual((modes, sent), ([0, 1, 2], 2))

    async def test_packets_may_arrive_in_any_order(self) -> None:
        modes, sent = await self._read([[self.LAST, self.FIRST, self.MIDDLE]])
        self.assertEqual((modes, sent), ([0, 1, 2], 1))

    async def test_nothing_is_kept_for_the_next_read(self) -> None:
        # Schedules may have changed in between
        silent = SilentSpa()
        silent.spa._protocol = LossyProtocol([[self.FIRST, self.MIDDLE]])
        with (
            patch.object(GeckoConfig, "PROTOCOL_TIMEOUT_IN_SECONDS", 0.05),
            self.assertLogs(level="WARNING"),
        ):
            self.assertIsNone(await silent.spa.async_get_watercare_schedules())
            silent.spa._protocol.answers = [[self.LAST]]
            self.assertIsNone(await silent.spa.async_get_watercare_schedules())


class TestScheduleTimeIncrement(IsolatedAsyncioTestCase):
    """The spa only has schedules on the hour and the half hour."""

    async def test_other_minutes_are_never_sent(self) -> None:
        silent = SilentSpa()
        for change in (
            silent.spa.async_add_watercare_schedule,
            silent.spa.async_modify_watercare_schedule,
        ):
            for minutes in ({"start_minute": 5}, {"stop_minute": 45}):
                schedule = dataclasses.replace(SCHEDULE, **minutes)
                with (
                    self.subTest(change=change.__name__, **minutes),
                    pytest.raises(ValueError, match="30 minute"),
                ):
                    await change(schedule)
        self.assertEqual(silent.protocol.sent, [])

    async def test_half_hours_are_sent(self) -> None:
        silent = SilentSpa()
        schedule = dataclasses.replace(SCHEDULE, start_minute=30, stop_minute=30)
        with (
            patch.object(GeckoConfig, "PROTOCOL_TIMEOUT_IN_SECONDS", 0.05),
            self.assertLogs(level="WARNING"),
        ):
            await silent.spa.async_modify_watercare_schedule(schedule)
        self.assertEqual(len(silent.protocol.sent), 1)

    async def test_a_schedule_with_other_minutes_can_be_deleted(self) -> None:
        silent = SilentSpa()
        schedule = dataclasses.replace(SCHEDULE, start_minute=5)
        with (
            patch.object(GeckoConfig, "PROTOCOL_TIMEOUT_IN_SECONDS", 0.05),
            self.assertLogs(level="WARNING"),
        ):
            await silent.spa.async_delete_watercare_schedule(schedule)
        self.assertEqual(len(silent.protocol.sent), 1)


if __name__ == "__main__":
    main()

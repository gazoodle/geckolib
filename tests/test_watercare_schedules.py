"""Unit tests for reading and changing watercare schedules on a spa."""  # noqa: INP001

import asyncio
import time
from typing import Any
from unittest import IsolatedAsyncioTestCase, main
from unittest.mock import patch

from context import (
    GeckoAsyncSpa,
    GeckoAsyncSpaDescriptor,
    GeckoConfig,
    GeckoSpaEvent,
    GeckoWatercareSchedule,
    GeckoWatercareScheduleType,
)

from geckolib.driver import GeckoAsyncUdpProtocol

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


if __name__ == "__main__":
    main()

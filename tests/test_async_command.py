"""Unit tests for the async command loop."""  # noqa: INP001

import asyncio
from unittest import TestCase, main

import context  # noqa: F401

from geckolib.utils.async_command import AsyncCmd


class Commands(AsyncCmd):
    """A command loop with commands that succeed, are slow, and fail."""

    def __init__(self) -> None:
        """Initialize the class."""
        self.ran: list[str] = []
        super().__init__()

    async def __aenter__(self) -> None:
        """Run when the async loop starts."""

    async def __aexit__(self, *_exc_info: object) -> None:
        """Run when the async loop stops."""

    async def do_slow(self, arg: str) -> None:
        """Finish a little later than it was queued."""
        await asyncio.sleep(0.05)
        self.ran.append(arg)

    async def do_asyncfail(self, _arg: str) -> None:
        """Fail on the async loop."""
        raise ValueError

    def do_syncfail(self, _arg: str) -> None:
        """Fail on the command loop."""
        raise ValueError


class TestAsyncCmd(TestCase):
    """Test the AsyncCmd class."""

    def run_commands(self, *commands: str) -> Commands:
        cmd = Commands()
        cmd.cmdqueue = list(commands)
        with self.assertLogs(level="ERROR"):
            cmd.cmdloop()
        self.assertFalse(cmd.thread.is_alive())
        return cmd

    def test_exit_waits_for_queued_async_commands(self) -> None:
        cmd = self.run_commands("asyncfail", "slow one", "slow two", "exit")
        self.assertEqual(cmd.ran, ["one", "two"])

    def test_failing_sync_command_does_not_stop_the_loop(self) -> None:
        cmd = self.run_commands("syncfail", "slow after", "exit")
        self.assertEqual(cmd.ran, ["after"])

    def test_end_of_input_exits(self) -> None:
        cmd = self.run_commands("asyncfail", "slow last", "EOF")
        self.assertEqual(cmd.ran, ["last"])


if __name__ == "__main__":
    main()

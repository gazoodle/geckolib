"""Unit tests for the inMix accessory."""  # noqa: INP001

import time
from typing import Any
from unittest import IsolatedAsyncioTestCase, TestCase, main
from unittest.mock import MagicMock

from context import GeckoAsyncSpa, GeckoAsyncSpaDescriptor

from geckolib.automation.inmix import GeckoInMix, GeckoInMixZone


def build_facade(number_of_zones: int) -> MagicMock:
    """Build a mock facade for a spa with an inMix pack."""
    accessors = {
        "InMix-PackType": MagicMock(value="inMix"),
        "InMix-NumberOfZones": MagicMock(value=number_of_zones),
    }
    for zone in range(1, 4):
        accessors[f"InMix-Synchro{zone}"] = MagicMock(value=f"ZONE{zone}")
        accessors[f"InMix-Mode{zone}"] = MagicMock(value="STATIC")
        for name in ["Color", "Speed", "RedLevel", "GreenLevel", "BlueLevel"]:
            accessors[f"InMix-{name}{zone}"] = MagicMock(value=0)

    facade = MagicMock(unique_id="spa")
    facade.name = "Spa"
    facade.spa.accessors = accessors
    facade.taskmanager.add_task.side_effect = lambda coro, *_: coro.close()
    return facade


class TestInMix(IsolatedAsyncioTestCase):
    """Test inMix construction for every zone count."""

    async def test_zone_counts(self) -> None:
        for count in range(4):
            with self.subTest(number_of_zones=count):
                inmix = GeckoInMix(build_facade(count))
                self.assertEqual(len(inmix.zones), count)
                self.assertEqual(inmix.syncro.is_available, count >= 2)
                self.assertEqual(
                    [inmix.zone_1.zone_key, inmix.zone_3.zone_key],
                    ["ZONE1", "ZONE3"],
                )

    async def test_synchro_options(self) -> None:
        self.assertEqual(
            GeckoInMix(build_facade(2)).syncro.states,
            ["None", "With Zone 1", "With Zone 2"],
        )


class TestInMixColour(TestCase):
    """Test the conversion between a colour and the inMix levels."""

    def test_levels_share_the_brightness(self) -> None:
        self.assertEqual(GeckoInMixZone.levels_from_rgb((255, 0, 0), 254), [254, 0, 0])
        self.assertEqual(
            GeckoInMixZone.levels_from_rgb((255, 137, 14), 255), [160, 86, 9]
        )
        self.assertEqual(GeckoInMixZone.levels_from_rgb((0, 0, 0), 255), [0, 0, 0])

    def test_levels_convert_back_to_the_colour(self) -> None:
        self.assertEqual(
            GeckoInMixZone.rgb_from_levels((160, 86, 9)), ((255, 137, 14), 255)
        )
        self.assertEqual(GeckoInMixZone.rgb_from_levels((0, 0, 0)), ((0, 0, 0), 1))


class FakeProtocol:
    """Just enough of the UDP protocol to capture what would be sent."""

    def __init__(self) -> None:
        """Initialize the class."""
        self.sent: list[bytes] = []

    def get_and_increment_sequence_counter(self, *, command: bool) -> int:  # noqa: ARG002
        return 0xF9

    async def get(self, create_func: Any, *_args: Any) -> Any:
        handler = create_func()
        self.sent.append(handler.send_bytes)
        return handler


class TestInMixWrite(IsolatedAsyncioTestCase):
    """Test which pack a write to the spa says it is for."""

    async def asyncSetUp(self) -> None:
        async def on_event(*_args: Any, **_kwargs: Any) -> None:
            pass

        descriptor = GeckoAsyncSpaDescriptor(b"TestID", "Test Name", (1, 2))
        self.spa = GeckoAsyncSpa(b"CLIENT", descriptor, None, on_event)
        self.spa._is_connected = True
        self.spa._last_ping = time.monotonic()
        self.spa._protocol = self.protocol = FakeProtocol()
        self.spa.pack_type = 10
        self.spa.config_version = 82
        self.spa.log_version = 81

    async def test_main_pack_write(self) -> None:
        await self.spa.async_on_set_value(100, 1, 7)
        self.assertIn(b"SPACK\xf9\x0a\x06F\x52\x51\x00\x64\x07", self.protocol.sent[0])

    async def test_inmix_write(self) -> None:
        await self.spa.struct.load_inmix_config_module(2)
        await self.spa.struct.load_inmix_log_module(1)

        # These are the bytes of a write captured from a spa that changed
        # colour: pack type 14, config 2, log 1, position 600.
        await self.spa.async_on_set_value(600, 7, bytes.fromhex("00050000ff890e"))
        self.assertIn(
            b"SPACK\xf9\x0e\x0cF\x02\x01\x02X\x00\x05\x00\x00\xff\x89\x0e",
            self.protocol.sent[0],
        )

        # A write outside the inMix block is still for the main pack.
        await self.spa.async_on_set_value(100, 1, 7)
        self.assertIn(b"SPACK\xf9\x0a\x06F\x52\x51\x00\x64\x07", self.protocol.sent[1])


if __name__ == "__main__":
    main()

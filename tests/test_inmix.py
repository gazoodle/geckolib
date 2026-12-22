"""Unit tests for the inMix accessory."""  # noqa: INP001

from unittest import IsolatedAsyncioTestCase, main
from unittest.mock import MagicMock

import context  # noqa: F401

from geckolib.automation.inmix import GeckoInMix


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


if __name__ == "__main__":
    main()

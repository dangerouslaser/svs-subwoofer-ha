"""Tests for a subwoofer that is off at startup or switched off later."""

from __future__ import annotations

import logging
import time
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.svs_subwoofer import coordinator as coordinator_module

from .conftest import FakeSubwoofer, SetupEntry, entity_id, settle

ALL_MODES = pytest.mark.parametrize("mode", ["periodic", "constant", "quiet"])


@pytest.fixture(autouse=True)
def short_interval():
    """Shorten the 30-second check interval to 0.1 seconds."""
    with patch.object(coordinator_module, "KEEP_ALIVE_INTERVAL", 0.1):
        yield


async def _restart_while_off(
    hass: HomeAssistant, sub: FakeSubwoofer, entry: MockConfigEntry
) -> None:
    """Simulate a Home Assistant restart with the sub off."""
    assert await hass.config_entries.async_unload(entry.entry_id)
    await sub.turn_off()
    await hass.config_entries.async_setup(entry.entry_id)
    await settle()


def _state(hass: HomeAssistant, platform: str, key: str) -> str:
    return hass.states.get(entity_id(hass, platform, key)).state


def _problems(caplog: pytest.LogCaptureFixture) -> list[str]:
    """Return warnings and errors logged by the integration."""
    return [
        record.getMessage()
        for record in caplog.records
        if record.name.startswith("custom_components.svs_subwoofer")
        and record.levelno >= logging.WARNING
    ]


@ALL_MODES
async def test_sub_that_is_off_at_the_start_is_not_a_failed_setup(
    hass: HomeAssistant,
    sub: FakeSubwoofer,
    setup_entry: SetupEntry,
    caplog: pytest.LogCaptureFixture,
    mode: str,
) -> None:
    """Setup succeeds without warnings and the settings are unknown."""
    entry = await setup_entry({"connection_mode": mode})
    await _restart_while_off(hass, sub, entry)
    await settle(1.0)
    assert entry.state is ConfigEntryState.LOADED
    assert _state(hass, "binary_sensor", "connected") == "off"
    assert _state(hass, "number", "volume") == "unknown"
    assert _state(hass, "select", "preset") == "unknown"
    assert not _problems(caplog)


@ALL_MODES
async def test_sub_is_connected_once_it_is_on(
    hass: HomeAssistant, sub: FakeSubwoofer, setup_entry: SetupEntry, mode: str
) -> None:
    """Home Assistant reads the settings automatically when the sub powers on."""
    entry = await setup_entry({"connection_mode": mode})
    await _restart_while_off(hass, sub, entry)
    sub.settings["VOLUME"] = -21
    sub.off = False
    await settle(1.0)
    assert _state(hass, "binary_sensor", "connected") == "on"
    assert _state(hass, "number", "volume") == "-21.0"


async def test_periodic_connects_once_and_then_leaves_the_sub_alone(
    hass: HomeAssistant, sub: FakeSubwoofer, setup_entry: SetupEntry
) -> None:
    """With refresh disabled, Periodic disconnects after the initial read."""
    entry = await setup_entry({"connection_mode": "periodic", "disconnect_after": 0.2})
    await _restart_while_off(hass, sub, entry)
    connects_before = sub.connects
    sub.off = False
    await settle(1.5)
    assert sub.connects == connects_before + 1
    assert not sub.client.is_connected
    assert entry.runtime_data._refresh_task.done()


async def test_sub_that_does_not_answer_when_it_comes_on_is_tried_again(
    hass: HomeAssistant, sub: FakeSubwoofer, setup_entry: SetupEntry
) -> None:
    """Home Assistant retries if the sub refuses the first connection."""
    entry = await setup_entry()
    await _restart_while_off(hass, sub, entry)
    sub.refuse_connects = 1
    sub.off = False
    await settle(1.0)
    assert _state(hass, "number", "volume") == "-15.0"


async def test_link_lost_during_the_first_connection_is_tried_again(
    hass: HomeAssistant, sub: FakeSubwoofer, setup_entry: SetupEntry
) -> None:
    """Home Assistant reconnects if the link drops during the first read."""
    entry = await setup_entry()
    await _restart_while_off(hass, sub, entry)
    # Only the first preset name arrives before the link drops
    sub.lose_settings = 1
    sub.drop_after_writes = 3
    sub.off = False
    await settle(1.0)
    assert _state(hass, "binary_sensor", "connected") == "on"
    assert _state(hass, "number", "volume") == "-15.0"


@ALL_MODES
async def test_lost_settings_are_asked_for_again(
    hass: HomeAssistant, sub: FakeSubwoofer, setup_entry: SetupEntry, mode: str
) -> None:
    """The settings read is retried even if the preset names arrive."""
    entry = await setup_entry({"connection_mode": mode})
    await _restart_while_off(hass, sub, entry)
    sub.lose_settings = 1
    sub.off = False
    with patch.object(coordinator_module, "LIVENESS_STALE_AFTER", 0.05):
        await settle(2.0)
    assert _state(hass, "number", "volume") == "-15.0"


async def test_command_to_a_sub_that_is_off_fails(
    hass: HomeAssistant, sub: FakeSubwoofer, setup_entry: SetupEntry
) -> None:
    """Setting the volume while the sub is off raises an error."""
    entry = await setup_entry()
    await _restart_while_off(hass, sub, entry)
    with pytest.raises(HomeAssistantError):
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": entity_id(hass, "number", "volume"), "value": -12},
            blocking=True,
        )


@ALL_MODES
async def test_sub_switched_off_later_is_not_warned_about(
    hass: HomeAssistant,
    sub: FakeSubwoofer,
    setup_entry: SetupEntry,
    caplog: pytest.LogCaptureFixture,
    mode: str,
) -> None:
    """Switching off a connected sub logs no warnings."""
    await setup_entry({"connection_mode": mode})
    await sub.turn_off()
    await settle(1.0)
    assert _state(hass, "binary_sensor", "connected") == "off"
    assert not _problems(caplog)


@pytest.mark.parametrize("mode", ["constant", "quiet"])
async def test_sub_that_was_off_is_reconnected_without_a_delay(
    hass: HomeAssistant, sub: FakeSubwoofer, setup_entry: SetupEntry, mode: str
) -> None:
    """Time spent offline does not delay the next connection."""
    await setup_entry({"connection_mode": mode})
    await sub.turn_off()
    await settle(1.0)
    sub.off = False
    await settle(1.0)
    assert _state(hass, "binary_sensor", "connected") == "on"


@pytest.mark.parametrize("mode", ["constant", "quiet"])
async def test_back_off_ends_once_the_sub_is_out_of_sight(
    hass: HomeAssistant, sub: FakeSubwoofer, setup_entry: SetupEntry, mode: str
) -> None:
    """The retry delay resets when Bluetooth stops listing the sub."""
    entry = await setup_entry({"connection_mode": mode})
    sub.refuse_connects = 100
    await sub.client.disconnect()
    await settle(1.0)
    assert entry.runtime_data._retry_at > time.monotonic() + 10
    # The cached Bluetooth entry expires
    await sub.turn_off()
    await settle(0.5)
    sub.refuse_connects = 0
    sub.off = False
    await settle(1.0)
    assert _state(hass, "binary_sensor", "connected") == "on"


async def test_unloading_stops_looking_for_the_sub(
    hass: HomeAssistant, sub: FakeSubwoofer, setup_entry: SetupEntry
) -> None:
    """Unloading the entry stops automatic connection attempts."""
    entry = await setup_entry()
    await _restart_while_off(hass, sub, entry)
    connects_before = sub.connects
    assert await hass.config_entries.async_unload(entry.entry_id)
    sub.off = False
    await settle(0.5)
    assert sub.connects == connects_before

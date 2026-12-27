"""SVS Subwoofer integration for Home Assistant.

Control SVS subwoofers via Bluetooth using the same protocol as the official SVS app.
Based on pySVS by Logon84: https://github.com/logon84/pySVS
"""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    CONF_ADDRESS,
    CONF_NAME,
    EVENT_HOMEASSISTANT_STOP,
    Platform,
)
from homeassistant.core import Event, HomeAssistant
from homeassistant.exceptions import ConfigEntryNotReady
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    CONF_DISCONNECT_AFTER,
    CONF_MEMBERS,
    CONF_RECONNECT_INTERVAL,
    CONNECTION_CONSTANT,
    CONNECTION_PERIODIC,
    CONNECTION_QUIET,
    DEFAULT_DISCONNECT_AFTER,
    DEFAULT_RECONNECT_INTERVAL,
    DOMAIN,
    SIGNAL_SUBWOOFERS_CHANGED,
    get_connection_mode,
)
from .coordinator import SVSSubwooferCoordinator, preset_store
from .helpers import is_group_entry
from .services import async_setup_services, async_unload_services
from .subwoofer_group import SVSGroup

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SWITCH,
]

# A group only has the settings it controls together
GROUP_PLATFORMS: list[Platform] = [Platform.NUMBER, Platform.SELECT]

type SVSConfigEntry = ConfigEntry[SVSSubwooferCoordinator]
type SVSGroupConfigEntry = ConfigEntry[SVSGroup]


async def async_setup_entry(
    hass: HomeAssistant, entry: SVSConfigEntry | SVSGroupConfigEntry
) -> bool:
    """Set up a subwoofer or a subwoofer group from a config entry."""
    if is_group_entry(entry):
        return await _async_setup_group(hass, entry)

    address = entry.data[CONF_ADDRESS]
    name = entry.data.get(CONF_NAME, "SVS Subwoofer")

    _LOGGER.debug("Setting up SVS Subwoofer: %s (%s)", name, address)

    mode = get_connection_mode(entry.options)
    coordinator = SVSSubwooferCoordinator(
        hass,
        entry.entry_id,
        address,
        name,
        keep_alive=mode == CONNECTION_CONSTANT,
        quiet_keep_alive=mode == CONNECTION_QUIET,
        idle_timeout=entry.options.get(CONF_DISCONNECT_AFTER, DEFAULT_DISCONNECT_AFTER),
        refresh_interval=(
            entry.options.get(CONF_RECONNECT_INTERVAL, DEFAULT_RECONNECT_INTERVAL)
            if mode == CONNECTION_PERIODIC
            else 0
        ),
    )

    # Register the device before connecting, so the firmware version and
    # model reported during the first connection have a device to go to
    # Named fields rather than unpacking DeviceInfo, which Home Assistant
    # 2026.12 deprecated when device infos became dataclasses
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, address)},
        connections={(dr.CONNECTION_BLUETOOTH, address)},
        name=coordinator.device_name,
        manufacturer="SVS",
    )

    await coordinator.async_load_preset_records()

    # A sub that is off or asleep has its Bluetooth off too. For one that has
    # been set up before (it has entities) that is an everyday state, not a
    # failed setup: start disconnected, as when it is switched off later on
    set_up_before = er.async_entries_for_config_entry(
        er.async_get(hass), entry.entry_id
    )
    if set_up_before and not coordinator.in_range:
        coordinator.async_wait_for_sub()
    else:
        # Not ready is not an error: Home Assistant logs the reason, shows it on
        # the integration, and retries, at once when Bluetooth sees the sub
        try:
            await coordinator.async_config_entry_first_refresh()
        except ConfigEntryNotReady:
            await coordinator.async_shutdown()
            raise
        except Exception as err:
            await coordinator.async_shutdown()
            raise ConfigEntryNotReady(f"Could not connect to {address}: {err}") from err

    # Store coordinator
    entry.runtime_data = coordinator
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = coordinator

    # Register services (once, when first device is added)
    if len(hass.data[DOMAIN]) == 1:
        await async_setup_services(hass)

    # Set up platforms
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    async_dispatcher_send(hass, SIGNAL_SUBWOOFERS_CHANGED)

    # Reload when options change so the connection mode takes effect
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    # Home Assistant does not unload config entries when it stops, so
    # disconnect explicitly instead of abandoning the BLE connection
    async def _async_stop(event: Event) -> None:
        await coordinator.async_shutdown()

    entry.async_on_unload(
        hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _async_stop)
    )

    _LOGGER.info("SVS Subwoofer %s (%s) set up successfully", name, address)
    return True


async def _async_setup_group(hass: HomeAssistant, entry: SVSGroupConfigEntry) -> bool:
    """Set up a subwoofer group.

    It does not wait for its subwoofers: its entities are unavailable until
    every one of them is set up.
    """
    entry.runtime_data = SVSGroup(hass, entry)
    await hass.config_entries.async_forward_entry_setups(entry, GROUP_PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: SVSConfigEntry | SVSGroupConfigEntry
) -> bool:
    """Unload a config entry."""
    if is_group_entry(entry):
        return await hass.config_entries.async_unload_platforms(entry, GROUP_PLATFORMS)

    _LOGGER.debug("Unloading SVS Subwoofer: %s", entry.title)

    # Unload platforms
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok:
        # Disconnect from device
        coordinator: SVSSubwooferCoordinator = hass.data[DOMAIN].pop(entry.entry_id)
        await coordinator.async_shutdown()
        async_dispatcher_send(hass, SIGNAL_SUBWOOFERS_CHANGED)

        # Unregister services when last device is removed
        if not hass.data[DOMAIN]:
            async_unload_services(hass)

    return unload_ok


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Clean up after a removed subwoofer.

    Deletes its recorded preset settings, and takes it out of its groups.
    """
    if is_group_entry(entry):
        return
    address = entry.data[CONF_ADDRESS].upper()
    await preset_store(hass, entry.data[CONF_ADDRESS]).async_remove()
    for group in hass.config_entries.async_entries(DOMAIN):
        members = group.options.get(CONF_MEMBERS, [])
        if is_group_entry(group) and address in (m.upper() for m in members):
            hass.config_entries.async_update_entry(
                group,
                options={
                    **group.options,
                    CONF_MEMBERS: [m for m in members if m.upper() != address],
                },
            )


async def _async_update_listener(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload the entry when its options change."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Reload config entry."""
    try:
        await async_unload_entry(hass, entry)
    except Exception as err:
        _LOGGER.error("Failed to unload SVS Subwoofer entry: %s", err)
        # Continue to try setup anyway to recover
    await async_setup_entry(hass, entry)

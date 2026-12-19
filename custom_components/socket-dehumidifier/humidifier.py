"""
How It Works

• Hysteresis Loop: With a target_humidity of 55 and tolerance of 2.0, the socket turns on when humidity reaches 57% (action: drying) and turns off once it drops to 53% (action: idle). This prevents rapid relay cycling.
• State Restoration: RestoreEntity preserves the enabled/disabled state and target humidity across Home Assistant restarts.
• Direct Switch Mode (Optional): If your dehumidifier has its own built-in humidistat and you only want the entity to directly mirror on/off state to the power socket without a humidity sensor, the sensor and hysteresis logic can be removed.

How the Protection Works

• Both Directions Protected: Enforces a minimum runtime (prevents rapid off-cycling) and a minimum rest time (allows refrigerant pressure to equalize before restarting).
• Automatic Deferred Execution: If the humidity crosses a threshold during the cooldown window, the integration schedules a callback to run the exact second the cooldown ends, ensuring the dehumidifier still responds without requiring another sensor update.
• Manual Override on Turn Off: Explicitly turning the humidifier entity off in the UI (async_turn_off) bypasses the lock so you can always shut the unit down immediately when needed.
• Restart Safe: Reads the socket's last_changed timestamp on Home Assistant startup so restarting HA won't immediately re-trigger a compressor that just shut off.

• Asymmetric Timers:
	• min_off_duration (default 5 min): Blocks turn_on until the compressor has rested long enough for refrigerant pressure to equalize.
	• min_on_duration (default 2 min): Blocks turn_off until the compressor has completed a meaningful run cycle.
• Power Monitoring & Tank-Full Detection:
	• When power_sensor_entity_id is configured, action only reports drying if both the socket is on and power draw is at or above power_threshold.
	• If the socket is on while wattage stays below power_threshold (for example, when the internal water tank is full and the compressor stops), action switches to idle and the diagnostic attribute tank_full_or_standby becomes true, which you can trigger notifications on in an automation.

How Auto-Shutoff Works

• Startup Grace Period (tank_full_grace_period): When the socket turns on, many dehumidifiers run only the fan or wait a few seconds before engaging the compressor. The watchdog waits for this grace period (default 1 min) before treating low wattage as a full tank.
• Latching Shutoff (tank_full_tripped): Once triggered, the integration turns off both the power socket and the humidifier entity itself (bypassing min_on_duration), and sets the attribute tank_full_tripped: true so you can trigger a phone notification.
• Resetting After Emptying: Turning the humidifier back on in Home Assistant clears tank_full_tripped and resumes normal hysteresis control (still respecting min_off_duration if you re-enable it immediately).
"""

"""Support for a dehumidifier wrapping a switch (power socket) entity."""
from __future__ import annotations

from datetime import datetime, timedelta
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components.humidifier import (
    PLATFORM_SCHEMA,
    HumidifierAction,
    HumidifierDeviceClass,
    HumidifierEntity,
    HumidifierEntityFeature,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    CONF_NAME,
    CONF_UNIQUE_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
import homeassistant.helpers.config_validation as cv
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
)
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

CONF_SOCKET_ENTITY_ID = "socket_entity_id"
CONF_SENSOR_ENTITY_ID = "sensor_entity_id"
CONF_POWER_SENSOR_ENTITY_ID = "power_sensor_entity_id"
CONF_POWER_THRESHOLD = "power_threshold"
CONF_TANK_FULL_AUTO_OFF = "tank_full_auto_off"
CONF_TANK_FULL_GRACE_PERIOD = "tank_full_grace_period"
CONF_TARGET_HUMIDITY = "target_humidity"
CONF_MIN_HUMIDITY = "min_humidity"
CONF_MAX_HUMIDITY = "max_humidity"
CONF_TOLERANCE = "tolerance"
CONF_MIN_ON_DURATION = "min_on_duration"
CONF_MIN_OFF_DURATION = "min_off_duration"

DEFAULT_NAME = "Socket Dehumidifier"
DEFAULT_TARGET_HUMIDITY = 55
DEFAULT_MIN_HUMIDITY = 30
DEFAULT_MAX_HUMIDITY = 80
DEFAULT_TOLERANCE = 2.0
DEFAULT_POWER_THRESHOLD = 30.0
DEFAULT_TANK_FULL_AUTO_OFF = True
DEFAULT_TANK_FULL_GRACE_PERIOD = timedelta(minutes=1)
DEFAULT_MIN_ON_DURATION = timedelta(minutes=2)
DEFAULT_MIN_OFF_DURATION = timedelta(minutes=5)

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_SOCKET_ENTITY_ID): cv.entity_id,
        vol.Required(CONF_SENSOR_ENTITY_ID): cv.entity_id,
        vol.Optional(CONF_POWER_SENSOR_ENTITY_ID): cv.entity_id,
        vol.Optional(CONF_POWER_THRESHOLD, default=DEFAULT_POWER_THRESHOLD): vol.All(
            vol.Coerce(float), vol.Range(min=0.0)
        ),
        vol.Optional(
            CONF_TANK_FULL_AUTO_OFF, default=DEFAULT_TANK_FULL_AUTO_OFF
        ): cv.boolean,
        vol.Optional(
            CONF_TANK_FULL_GRACE_PERIOD, default=DEFAULT_TANK_FULL_GRACE_PERIOD
        ): cv.time_period,
        vol.Optional(CONF_NAME, default=DEFAULT_NAME): cv.string,
        vol.Optional(CONF_UNIQUE_ID): cv.string,
        vol.Optional(CONF_TARGET_HUMIDITY, default=DEFAULT_TARGET_HUMIDITY): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=100)
        ),
        vol.Optional(CONF_MIN_HUMIDITY, default=DEFAULT_MIN_HUMIDITY): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=100)
        ),
        vol.Optional(CONF_MAX_HUMIDITY, default=DEFAULT_MAX_HUMIDITY): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=100)
        ),
        vol.Optional(CONF_TOLERANCE, default=DEFAULT_TOLERANCE): vol.All(
            vol.Coerce(float), vol.Range(min=0.0, max=20.0)
        ),
        vol.Optional(
            CONF_MIN_ON_DURATION, default=DEFAULT_MIN_ON_DURATION
        ): cv.time_period,
        vol.Optional(
            CONF_MIN_OFF_DURATION, default=DEFAULT_MIN_OFF_DURATION
        ): cv.time_period,
    }
)


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Set up the Socket Dehumidifier platform."""
    async_add_entities(
        [
            SocketDehumidifier(
                name=config[CONF_NAME],
                unique_id=config.get(CONF_UNIQUE_ID),
                socket_entity_id=config[CONF_SOCKET_ENTITY_ID],
                sensor_entity_id=config[CONF_SENSOR_ENTITY_ID],
                power_sensor_entity_id=config.get(CONF_POWER_SENSOR_ENTITY_ID),
                power_threshold=config[CONF_POWER_THRESHOLD],
                tank_full_auto_off=config[CONF_TANK_FULL_AUTO_OFF],
                tank_full_grace_period=config[CONF_TANK_FULL_GRACE_PERIOD],
                target_humidity=config[CONF_TARGET_HUMIDITY],
                min_humidity=config[CONF_MIN_HUMIDITY],
                max_humidity=config[CONF_MAX_HUMIDITY],
                tolerance=config[CONF_TOLERANCE],
                min_on_duration=config[CONF_MIN_ON_DURATION],
                min_off_duration=config[CONF_MIN_OFF_DURATION],
            )
        ]
    )


class SocketDehumidifier(HumidifierEntity, RestoreEntity):
    """Representation of a dehumidifier controlled via a smart socket."""

    _attr_device_class = HumidifierDeviceClass.DEHUMIDIFIER
    _attr_supported_features = HumidifierEntityFeature(0)

    def __init__(
        self,
        name: str,
        unique_id: str | None,
        socket_entity_id: str,
        sensor_entity_id: str,
        power_sensor_entity_id: str | None,
        power_threshold: float,
        tank_full_auto_off: bool,
        tank_full_grace_period: timedelta,
        target_humidity: int,
        min_humidity: int,
        max_humidity: int,
        tolerance: float,
        min_on_duration: timedelta,
        min_off_duration: timedelta,
    ) -> None:
        """Initialize the dehumidifier."""
        self._attr_name = name
        self._attr_unique_id = unique_id
        self._socket_entity_id = socket_entity_id
        self._sensor_entity_id = sensor_entity_id
        self._power_sensor_entity_id = power_sensor_entity_id
        self._power_threshold = power_threshold
        self._tank_full_auto_off = tank_full_auto_off
        self._tank_full_grace_period = tank_full_grace_period
        self._attr_target_humidity = target_humidity
        self._attr_min_humidity = min_humidity
        self._attr_max_humidity = max_humidity
        self._tolerance = tolerance
        self._min_on_duration = min_on_duration
        self._min_off_duration = min_off_duration

        self._attr_is_on = False
        self._attr_current_humidity: float | None = None
        self._current_power: float | None = None
        self._socket_active = False
        self._tank_full_tripped = False
        self._last_toggle_time: datetime | None = None
        self._cancel_cycle_timer: CALLBACK_TYPE | None = None
        self._cancel_tank_full_timer: CALLBACK_TYPE | None = None

    async def async_added_to_hass(self) -> None:
        """Run when entity is added to Home Assistant."""
        await super().async_added_to_hass()

        if (last_state := await self.async_get_last_state()) is not None:
            self._attr_is_on = last_state.state == STATE_ON
            if (saved_target := last_state.attributes.get("humidity")) is not None:
                self._attr_target_humidity = int(saved_target)

        tracked_entities = [self._sensor_entity_id, self._socket_entity_id]
        if self._power_sensor_entity_id:
            tracked_entities.append(self._power_sensor_entity_id)

        self.async_on_remove(
            async_track_state_change_event(
                self.hass,
                tracked_entities,
                self._async_state_changed,
            )
        )

        self._update_sensor_state()
        self._update_socket_state()
        self._update_power_state()
        self._evaluate_tank_full_watchdog()
        await self._async_control_dehumidifier()

    async def async_will_remove_from_hass(self) -> None:
        """Cancel pending timers when entity is removed."""
        self._cancel_all_timers()
        await super().async_will_remove_from_hass()

    @callback
    def _cancel_all_timers(self) -> None:
        """Cancel both cycle and tank-full timers."""
        if self._cancel_cycle_timer:
            self._cancel_cycle_timer()
            self._cancel_cycle_timer = None
        if self._cancel_tank_full_timer:
            self._cancel_tank_full_timer()
            self._cancel_tank_full_timer = None

    @callback
    def _async_state_changed(self, event: Event[EventStateChangedData]) -> None:
        """Handle state changes for tracked entities."""
        entity_id = event.data["entity_id"]
        if entity_id == self._sensor_entity_id:
            self._update_sensor_state()
        elif entity_id == self._socket_entity_id:
            self._update_socket_state()
        elif entity_id == self._power_sensor_entity_id:
            self._update_power_state()

        self._evaluate_tank_full_watchdog()
        self.hass.async_create_task(self._async_control_dehumidifier())
        self.async_write_ha_state()

    @callback
    def _update_sensor_state(self) -> None:
        """Update current humidity from the tracked sensor."""
        state = self.hass.states.get(self._sensor_entity_id)
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            self._attr_current_humidity = None
            return
        try:
            self._attr_current_humidity = float(state.state)
        except ValueError:
            _LOGGER.warning(
                "Invalid humidity reading from %s: %s",
                self._sensor_entity_id,
                state.state,
            )
            self._attr_current_humidity = None

    @callback
    def _update_power_state(self) -> None:
        """Update current wattage from the optional power sensor."""
        if not self._power_sensor_entity_id:
            return
        state = self.hass.states.get(self._power_sensor_entity_id)
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE):
            self._current_power = None
            return
        try:
            self._current_power = float(state.state)
        except ValueError:
            _LOGGER.warning(
                "Invalid power reading from %s: %s",
                self._power_sensor_entity_id,
                state.state,
            )
            self._current_power = None

    @callback
    def _update_socket_state(self) -> None:
        """Update internal tracking of the power socket state."""
        state = self.hass.states.get(self._socket_entity_id)
        new_active = state is not None and state.state == STATE_ON

        if new_active != self._socket_active:
            self._last_toggle_time = dt_util.utcnow()
        elif self._last_toggle_time is None and state is not None:
            self._last_toggle_time = state.last_changed

        self._socket_active = new_active

    @property
    def _is_compressor_drawing_power(self) -> bool:
        """Return True if power sensor indicates active compressor load."""
        if not self._power_sensor_entity_id or self._current_power is None:
            return self._socket_active
        return self._current_power >= self._power_threshold

    @property
    def _is_low_power_standby(self) -> bool:
        """Return True when socket is ON but power draw is below threshold."""
        return bool(
            self._power_sensor_entity_id
            and self._socket_active
            and self._current_power is not None
            and self._current_power < self._power_threshold
        )

    @callback
    def _evaluate_tank_full_watchdog(self) -> None:
        """Start or cancel the tank-full auto-shutoff timer based on power draw."""
        if (
            not self._tank_full_auto_off
            or not self._power_sensor_entity_id
            or not self._attr_is_on
            or not self._is_low_power_standby
        ):
            if self._cancel_tank_full_timer:
                self._cancel_tank_full_timer()
                self._cancel_tank_full_timer = None
            return

        # Already counting down
        if self._cancel_tank_full_timer is not None:
            return

        grace_seconds = self._tank_full_grace_period.total_seconds()
        if grace_seconds <= 0:
            self.hass.async_create_task(self._async_handle_tank_full_trip())
            return

        @callback
        def _grace_period_expired(_now: datetime) -> None:
            self._cancel_tank_full_timer = None
            if self._attr_is_on and self._is_low_power_standby:
                self.hass.async_create_task(self._async_handle_tank_full_trip())

        self._cancel_tank_full_timer = async_call_later(
            self.hass, grace_seconds, _grace_period_expired
        )

    async def _async_handle_tank_full_trip(self) -> None:
        """Shut down dehumidifier and socket when tank-full condition persists."""
        _LOGGER.info(
            "%s detected low power draw (< %s W) for %s; turning off (tank full)",
            self.entity_id,
            self._power_threshold,
            self._tank_full_grace_period,
        )
        self._tank_full_tripped = True
        self._attr_is_on = False
        await self._async_set_socket(False, bypass_lock=True)
        self.async_write_ha_state()

    @property
    def action(self) -> HumidifierAction | None:
        """Return the current running action."""
        if not self._attr_is_on:
            return HumidifierAction.OFF
        if self._socket_active and self._is_compressor_drawing_power:
            return HumidifierAction.DRYING
        return HumidifierAction.IDLE

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return diagnostic attributes for timers and power monitoring."""
        attrs: dict[str, Any] = {
            "min_on_duration_seconds": int(self._min_on_duration.total_seconds()),
            "min_off_duration_seconds": int(self._min_off_duration.total_seconds()),
        }
        if self._last_toggle_time is not None:
            attrs["last_socket_toggle"] = self._last_toggle_time.isoformat()

        if self._power_sensor_entity_id:
            attrs["current_power_w"] = self._current_power
            attrs["power_threshold_w"] = self._power_threshold
            attrs["compressor_running"] = (
                self._socket_active and self._is_compressor_drawing_power
            )
            attrs["tank_full_or_standby"] = self._is_low_power_standby
            attrs["tank_full_tripped"] = self._tank_full_tripped

        return attrs

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the dehumidifier controller and clear any tank-full latch."""
        self._tank_full_tripped = False
        self._attr_is_on = True
        await self._async_control_dehumidifier()
        self._evaluate_tank_full_watchdog()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the dehumidifier controller and turn off the socket."""
        self._attr_is_on = False
        if self._cancel_tank_full_timer:
            self._cancel_tank_full_timer()
            self._cancel_tank_full_timer = None
        await self._async_control_dehumidifier(force_off=True)
        self.async_write_ha_state()

    async def async_set_humidity(self, humidity: int) -> None:
        """Set new target humidity."""
        self._attr_target_humidity = humidity
        await self._async_control_dehumidifier()
        self.async_write_ha_state()

    def _get_remaining_lock_duration(self, target_on: bool) -> timedelta | None:
        """Return remaining lock duration based on whether turning on or off."""
        if self._last_toggle_time is None:
            return None

        required_duration = (
            self._min_off_duration if target_on else self._min_on_duration
        )

        if required_duration.total_seconds() <= 0:
            return None

        elapsed = dt_util.utcnow() - self._last_toggle_time
        if elapsed < required_duration:
            return required_duration - elapsed
        return None

    @callback
    def _schedule_cycle_recheck(self, delay: timedelta) -> None:
        """Schedule a control re-evaluation right after the cooldown expires."""
        if self._cancel_cycle_timer:
            self._cancel_cycle_timer()

        @callback
        def _timer_expired(_now: datetime) -> None:
            self._cancel_cycle_timer = None
            self.hass.async_create_task(self._async_control_dehumidifier())

        self._cancel_cycle_timer = async_call_later(
            self.hass, delay.total_seconds() + 1.0, _timer_expired
        )

    async def _async_control_dehumidifier(self, force_off: bool = False) -> None:
        """Evaluate humidity against target + tolerance with short-cycle protection."""
        if not self._attr_is_on:
            if self._socket_active:
                await self._async_set_socket(False, bypass_lock=force_off)
            return

        if self._attr_current_humidity is None or self._attr_target_humidity is None:
            return

        upper_bound = self._attr_target_humidity + self._tolerance
        lower_bound = self._attr_target_humidity - self._tolerance

        if self._attr_current_humidity >= upper_bound and not self._socket_active:
            await self._async_set_socket(True)
        elif self._attr_current_humidity <= lower_bound and self._socket_active:
            await self._async_set_socket(False)

    async def _async_set_socket(self, turn_on: bool, bypass_lock: bool = False) -> None:
        """Call Home Assistant service to toggle the wrapped switch if unlocked."""
        if (
            not bypass_lock
            and (remaining := self._get_remaining_lock_duration(turn_on)) is not None
        ):
            _LOGGER.debug(
                "%s short-cycle protection active; delaying %s for %s seconds",
                self.entity_id,
                "turn_on" if turn_on else "turn_off",
                int(remaining.total_seconds()),
            )
            self._schedule_cycle_recheck(remaining)
            return

        if self._cancel_cycle_timer:
            self._cancel_cycle_timer()
            self._cancel_cycle_timer = None

        self._last_toggle_time = dt_util.utcnow()
        service = SERVICE_TURN_ON if turn_on else SERVICE_TURN_OFF
        await self.hass.services.async_call(
            "switch",
            service,
            {ATTR_ENTITY_ID: self._socket_entity_id},
            blocking=False,
        )


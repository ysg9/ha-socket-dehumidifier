"""Support for a dehumidifier wrapping a switch (power socket) entity."""
from datetime import datetime, timedelta, timezone
import logging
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
    STATE_OFF,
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
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

CONF_SOCKET_ENTITY_ID = "socket_entity_id"
CONF_SENSOR_POWER_ON = "sensor_power_on"
CONF_SENSOR_POWER_OFF = "sensor_power_off"

CONF_POWER_TOGGLE_PROTECT = "power_toggle_protect"
CONF_POWER_TOGGLE_COUNTDOWN_ENTITY_ID = "power_toggle_countdown_entity_id"
CONF_POWER_ON_DELAY = "power_on_delay"
CONF_POWER_OFF_DELAY = "power_off_delay"

CONF_POWER_SENSOR_ENTITY_ID = "power_sensor_entity_id"
CONF_POWER_THRESHOLD = "power_threshold"

CONF_TANK_FULL_AUTO_OFF = "tank_full_auto_off"
CONF_TANK_FULL_GRACE_PERIOD = "tank_full_grace_period"
CONF_TANK_FULL_CHECK_INTERVAL = "tank_full_check_interval"

CONF_SENSOR_ENTITY_ID = "sensor_entity_id"
CONF_TARGET_HUMIDITY = "target_humidity"
CONF_MIN_HUMIDITY = "min_humidity"
CONF_MAX_HUMIDITY = "max_humidity"
CONF_TOLERANCE_LOW = "tolerance_low"
CONF_TOLERANCE_HIGH = "tolerance_high"

DEFAULT_NAME = "Socket Dehumidifier"
DEFAULT_SENSOR_POWER_ON = False
DEFAULT_SENSOR_POWER_OFF = False
DEFAULT_POWER_TOGGLE_PROTECT = True
DEFAULT_POWER_ON_DELAY = 120
DEFAULT_POWER_OFF_DELAY = 120
DEFAULT_POWER_THRESHOLD = 5
DEFAULT_TANK_FULL_AUTO_OFF = True
DEFAULT_TANK_FULL_GRACE_PERIOD = 60
DEFAULT_TANK_FULL_CHECK_INTERVAL = timedelta(seconds=60)
DEFAULT_TARGET_HUMIDITY = 50
DEFAULT_MIN_HUMIDITY = 30
DEFAULT_MAX_HUMIDITY = 80
DEFAULT_TOLERANCE_LOW = 2.0
DEFAULT_TOLERANCE_HIGH = 15.0

MODE_DIRECT = "Direct control"
MODE_HYGROSTAT_ON = "Hygrostat on"
MODE_HYGROSTAT_OFF = "Hygrostat off"
MODE_HYGROSTAT_ONOFF = "Hygrostat on/off"

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_SOCKET_ENTITY_ID): cv.entity_id,

        vol.Optional(CONF_SENSOR_ENTITY_ID): cv.entity_id,
        vol.Optional(
            CONF_SENSOR_POWER_ON, default=DEFAULT_SENSOR_POWER_ON
        ): cv.boolean,
        vol.Optional(
            CONF_SENSOR_POWER_OFF, default=DEFAULT_SENSOR_POWER_OFF
        ): cv.boolean,

        vol.Optional(CONF_POWER_SENSOR_ENTITY_ID): cv.entity_id,
        vol.Optional(CONF_POWER_THRESHOLD, default=DEFAULT_POWER_THRESHOLD): vol.All(
            vol.Coerce(float), vol.Range(min=0.0)
        ),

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
        vol.Optional(CONF_TOLERANCE_LOW, default=DEFAULT_TOLERANCE_LOW): vol.All(
            vol.Coerce(float), vol.Range(min=0.0, max=20.0)
        ),
        vol.Optional(CONF_TOLERANCE_HIGH, default=DEFAULT_TOLERANCE_HIGH): vol.All(
            vol.Coerce(float), vol.Range(min=0.0, max=20.0)
        ),

        vol.Optional(
            CONF_POWER_TOGGLE_PROTECT, default=DEFAULT_POWER_TOGGLE_PROTECT
        ): cv.boolean,
        vol.Optional(CONF_POWER_TOGGLE_COUNTDOWN_ENTITY_ID): cv.entity_id,
        vol.Optional(CONF_POWER_ON_DELAY, default=DEFAULT_POWER_ON_DELAY): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=21600)
        ),
        vol.Optional(CONF_POWER_OFF_DELAY, default=DEFAULT_POWER_OFF_DELAY): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=21600)
        ),

        vol.Optional(
            CONF_TANK_FULL_AUTO_OFF, default=DEFAULT_TANK_FULL_AUTO_OFF
        ): cv.boolean,
        vol.Optional(CONF_TANK_FULL_GRACE_PERIOD, default=DEFAULT_TANK_FULL_GRACE_PERIOD): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=120)
        ),
        vol.Optional(
            CONF_TANK_FULL_CHECK_INTERVAL, default=DEFAULT_TANK_FULL_CHECK_INTERVAL
        ): cv.time_period,
    }
)

async def async_setup_platform(hass, config, async_add_entities, discovery_info=None):
    """Set up the Socket Dehumidifier platform."""
    #_LOGGER.warning("Setting up the socket_dehumidifier platform")
    async_add_entities(
        [
            SocketDehumidifier(
                hass=hass,
                name=config.get(CONF_NAME),
                unique_id=config.get(CONF_UNIQUE_ID),
                socket_entity_id=config.get(CONF_SOCKET_ENTITY_ID),
                sensor_entity_id=config.get(CONF_SENSOR_ENTITY_ID),
                sensor_power_on=config.get(CONF_SENSOR_POWER_ON),
                sensor_power_off=config.get(CONF_SENSOR_POWER_OFF),
                power_toggle_protect=config.get(CONF_POWER_TOGGLE_PROTECT),
                power_toggle_countdown_entity_id=config.get(CONF_POWER_TOGGLE_COUNTDOWN_ENTITY_ID),
                power_on_delay=config.get(CONF_POWER_ON_DELAY),
                power_off_delay=config.get(CONF_POWER_OFF_DELAY),
                power_sensor_entity_id=config.get(CONF_POWER_SENSOR_ENTITY_ID),
                power_threshold=config.get(CONF_POWER_THRESHOLD),
                tank_full_auto_off=config.get(CONF_TANK_FULL_AUTO_OFF),
                tank_full_grace_period=config.get(CONF_TANK_FULL_GRACE_PERIOD),
                tank_full_check_interval=config.get(CONF_TANK_FULL_CHECK_INTERVAL),
                target_humidity=config.get(CONF_TARGET_HUMIDITY),
                min_humidity=config.get(CONF_MIN_HUMIDITY),
                max_humidity=config.get(CONF_MAX_HUMIDITY),
                tolerance_low=config.get(CONF_TOLERANCE_LOW),
                tolerance_high=config.get(CONF_TOLERANCE_HIGH),
            )
        ]
    )


class SocketDehumidifier(HumidifierEntity, RestoreEntity):
    """Representation of a dehumidifier controlled via a smart socket."""

    _attr_device_class = HumidifierDeviceClass.DEHUMIDIFIER
    _attr_supported_features = HumidifierEntityFeature.MODES
    _attr_available_modes = [
        MODE_DIRECT,
        MODE_HYGROSTAT_ON,
        MODE_HYGROSTAT_OFF,
        MODE_HYGROSTAT_ONOFF
    ]

    def __init__(
        self, hass,
        name,
        unique_id,
        socket_entity_id,
        sensor_entity_id,
        sensor_power_on,
        sensor_power_off,
        power_toggle_protect,
        power_toggle_countdown_entity_id,
        power_on_delay,
        power_off_delay,
        power_sensor_entity_id,
        power_threshold,
        tank_full_auto_off,
        tank_full_grace_period,
        tank_full_check_interval,
        target_humidity,
        min_humidity,
        max_humidity,
        tolerance_low,
        tolerance_high,
    ):
        """Initialize the dehumidifier."""
        _LOGGER.debug("init dehumidifier")
        self._attr_name = name
        self._attr_unique_id = unique_id
        self._attr_mode = MODE_DIRECT
        self._socket_entity_id = socket_entity_id
        self._sensor_entity_id = sensor_entity_id
        self._sensor_power_on = sensor_power_on
        self._sensor_power_off = sensor_power_off
        self._power_toggle_protect = True
        self._power_toggle_countdown_entity_id = power_toggle_countdown_entity_id
        self._power_toggle_countdown = None
        self._power_on_delay = power_on_delay
        self._power_off_delay = power_off_delay
        self._power_sensor_entity_id = power_sensor_entity_id
        self._power_threshold = power_threshold
        self._tank_full_auto_off = tank_full_auto_off
        self._tank_full_grace_period = tank_full_grace_period
        self._tank_full_check_interval = tank_full_check_interval

        self._attr_target_humidity = target_humidity
        self._attr_min_humidity = min_humidity
        self._attr_max_humidity = max_humidity
        self._tolerance_low = tolerance_low
        self._tolerance_high = tolerance_high

        self._attr_is_on = False
        self._attr_current_humidity = None
        self._current_power = None
        self._socket_active = None
        self._tank_full_auto_off_tripped = False
        self._last_tank_full_check = None
        self._last_toggle_time = None
        self._last_socket_on = None
        self._last_socket_off = None
        self._socket_on_duration = None
        self._socket_off_duration = None

    async def async_added_to_hass(self):
        """Run when entity is added to Home Assistant."""
        await super().async_added_to_hass()
        _LOGGER.debug("async_added_to_hass %s", self._attr_unique_id)

        # track the MQTT entities to wait for them to initialize
        entities_to_track = [self._socket_entity_id]
        if self._sensor_entity_id:
            entities_to_track.append(self._sensor_entity_id)
        if self._power_sensor_entity_id:
            entities_to_track.append(self._power_sensor_entity_id)
        if self._power_toggle_countdown_entity_id:
            entities_to_track.append(self._power_toggle_countdown_entity_id)
        # register callback and react to state changes
        self.async_on_remove(
            async_track_state_change_event(
                self.hass,
                entities_to_track,
                self._async_state_changed
            )
        )

        # tank_full_check: register callback to be run every interval
        self.async_on_remove(
            async_track_time_interval(
                self.hass,
                self._async_check_tank_full,
                self._tank_full_check_interval
            )
        )

        # restore states
        last_state = await self.async_get_last_state()
        restored_mode = MODE_DIRECT
        if last_state is not None:
            #self._attr_is_on = (last_state.state == STATE_ON)
            m = last_state.attributes.get("mode")
            if m in self._attr_available_modes:
                restored_mode = m
            self._attr_mode = restored_mode
            # dehumidifier state is default off.
            # only set dehumidifier state if using hygrostat for power on.
            if self._attr_mode in (MODE_HYGROSTAT_ON, MODE_HYGROSTAT_ONOFF):
                self._attr_is_on = (last_state.state == STATE_ON)

            raw_ts = last_state.attributes.get("last_socket_on")
            if isinstance(raw_ts, str):
                parsed = dt_util.parse_datetime(raw_ts)
                if parsed is not None:
                    self._last_socket_on = dt_util.as_utc(parsed)
            elif isinstance(raw_ts, datetime):
                self._last_socket_on = dt_util.as_utc(raw_ts)
            self._socket_on_duration = last_state.attributes.get("socket_on_duration")

            raw_ts = last_state.attributes.get("last_socket_off")
            if isinstance(raw_ts, str):
                parsed = dt_util.parse_datetime(raw_ts)
                if parsed is not None:
                    self._last_socket_off = dt_util.as_utc(parsed)
            elif isinstance(raw_ts, datetime):
                self._last_socket_off = dt_util.as_utc(raw_ts)
            self._socket_off_duration = last_state.attributes.get("socket_off_duration")

            raw_ts = last_state.attributes.get("last_tank_full_check")
            if isinstance(raw_ts, str):
                parsed = dt_util.parse_datetime(raw_ts)
                if parsed is not None:
                    self._last_tank_full_check = dt_util.as_utc(parsed)
            elif isinstance(raw_ts, datetime):
                self._last_tank_full_check = dt_util.as_utc(raw_ts)
            self._tank_full_auto_off_tripped = last_state.attributes.get("tank_full_auto_off_tripped", False)

            saved_target = last_state.attributes.get("target_humidity")
            if saved_target is not None:
                self._attr_target_humidity = int(saved_target)

            self.async_write_ha_state()

    @property
    def _is_compressor_drawing_power(self):
        """Return True if power sensor indicates active compressor load."""
        if not self._power_sensor_entity_id or self._current_power is None:
            return (self._socket_active == STATE_ON)
        return self._current_power >= self._power_threshold

    @property
    def _is_low_power_standby(self):
        """Return True when socket is ON but power draw is below threshold."""
        return bool(
            self._power_sensor_entity_id
            and self._socket_active is not None
            and self._socket_active == STATE_ON
            and self._current_power is not None
            and self._current_power < self._power_threshold
        )

    @property
    def _is_below_low_humidity(self):
        """Return True when current humidity is below low threshold."""
        humidity_low = (float(self._attr_target_humidity) - float(self._tolerance_low))
        return bool(
            self._sensor_entity_id
            and self._socket_active is not None
            and self._socket_active == STATE_ON
            and self._attr_current_humidity is not None
            and self._attr_current_humidity < humidity_low
        )

    @property
    def _is_above_high_humidity(self):
        """Return True when current humidity is above high threshold."""
        humidity_high = (float(self._attr_target_humidity) + float(self._tolerance_high))
        return bool(
            self._sensor_entity_id
            and self._socket_active is not None
            and self._socket_active == STATE_OFF
            and self._attr_current_humidity is not None
            and self._attr_current_humidity > humidity_high
        )

    @property
    def action(self):
        """Return the current running action."""
        if not self._attr_is_on:
            return HumidifierAction.OFF
        if (self._socket_active == STATE_ON) and self._is_compressor_drawing_power:
            return HumidifierAction.DRYING
        return HumidifierAction.IDLE

    @property
    def extra_state_attributes(self):
        """Return extra attributes."""
        def format_seconds_hms(seconds):
            try:
                s = int(seconds)
                hours, remainder = divmod(s, 3600)
                mins, secs =divmod(remainder, 60)
                return f"{hours:02d}:{mins:02d}:{secs:02d}"
            except:
                return None

        attrs = {
            "socket_state": self._socket_active,
            "power_toggle_mode": self._attr_mode,
            "power_toggle_protect": self._power_toggle_protect,
            "power_toggle_countdown": self._power_toggle_countdown,
            "power_on_delay_secs": self._power_on_delay,
            "power_off_delay_secs": self._power_off_delay,
            "tolerance_low": self._tolerance_low,
            "tolerance_high": self._tolerance_high,
            "socket_on_duration": format_seconds_hms(self._socket_on_duration),
            "socket_off_duration": format_seconds_hms(self._socket_off_duration),
        }
        if self._last_toggle_time:
            attrs["last_socket_toggle"] = dt_util.as_local(self._last_toggle_time)
        if self._last_socket_on:
            attrs["last_socket_on"] = dt_util.as_local(self._last_socket_on)
        if self._last_socket_off:
            attrs["last_socket_off"] = dt_util.as_local(self._last_socket_off)

        if self._sensor_entity_id:
            attrs["below_low_humidity"] = self._is_below_low_humidity
            attrs["above_high_humidity"] = self._is_above_high_humidity

        if self._power_sensor_entity_id:
            attrs["current_power_w"] = self._current_power
            attrs["power_threshold_w"] = self._power_threshold
            attrs["compressor_running"] = self._is_compressor_drawing_power
            attrs["tank_full"] = self._is_low_power_standby
            attrs["tank_full_auto_off_tripped"] = self._tank_full_auto_off_tripped
            if self._last_tank_full_check:
                attrs["last_tank_full_check"] = dt_util.as_local(self._last_tank_full_check)

        return attrs

    async def async_set_mode(self, mode):
        """Set new mode."""
        if mode not in self._attr_available_modes:
            raise ValueError("Unsupported mode: %s %s", self._attr_unique_id, mode)
        self._attr_mode = mode
        self.async_write_ha_state()

    async def async_set_humidity(self, humidity):
        """Set new target humidity."""
        if humidity is None:
            return
        if humidity < self._attr_min_humidity or humidity > self._attr_max_humidity:
            _LOGGER.warning("The target humidity value is out of min/max range")
            return
        self._attr_target_humidity = humidity
        #await self._async_control_dehumidifier()
        self.async_write_ha_state()

    async def _async_get_state(self, entity_id):
        """Get entity state."""
        #_LOGGER.debug("get entity state: %s", entity_id)
        cur_state = self.hass.states.get(entity_id)
        if cur_state is None:
            _LOGGER.debug("get entity state: failed for %s", entity_id)
            return None
        _LOGGER.debug("get entity state: %s is %s", entity_id, cur_state.state)
        if entity_id == self._socket_entity_id:
            self._socket_active = cur_state.state
            self.async_write_ha_state()
        return cur_state

    async def _async_set_socket_toggle_countdown(self, delay):
        """Set the socket toggle countdown."""
        if not self._power_toggle_countdown_entity_id:
            _LOGGER.warning("set socket countdown: failed, countdown entity_id not set")
            return
        _LOGGER.warning(
            "set socket countdown: %s %d",
            self._attr_unique_id,
            delay
        )
        await self.hass.services.async_call(
            domain="number",
            service="set_value",
            service_data={
                "entity_id": self._power_toggle_countdown_entity_id,
                "value": delay
            },
            blocking=False,
        )
        self._power_toggle_countdown = delay
        self.async_write_ha_state()

    async def _async_set_socket_state(self, turn_on):
        """Turn on or off the socket."""
        # try to get the current state
        cur_state = await self._async_get_state(self._socket_entity_id)
        if cur_state is None or cur_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            _LOGGER.debug("set socket state: %s failed, cannot get current state", self._socket_entity_id)
            return

        # set state to ON (turn on), but already in ON state
        if cur_state.state == STATE_ON and turn_on: 
            _LOGGER.debug(
                "set socket state: %s set on, socket already on, not triggered",
                self._attr_unique_id
            )
            self._socket_active = cur_state.state
            self._last_toggle_time = cur_state.last_changed
            self.async_write_ha_state()
            # need to check tank full when socket is already on?
            #await self._async_check_tank_full() # check tank when socket is on
            await self._async_update_dehumidifier_state(socket_state=cur_state)
            return

        # set state to OFF (turn off), but already in OFF state
        if cur_state.state == STATE_OFF and not turn_on:
            _LOGGER.debug(
                "set socket state: %s set off, socket already off, not triggered",
                self._attr_unique_id
            )
            self._socket_active = cur_state.state
            self._last_toggle_time = cur_state.last_changed
            self._tank_full_auto_off_tripped = False # reset tank_full_auto_off_tripped
            self.async_write_ha_state()
            await self._async_update_dehumidifier_state(socket_state=cur_state)
            return

        # toggle the state
        _LOGGER.warning(
            "set socket state: %s %s",
            self._attr_unique_id,
            "on" if turn_on else "off"
        )
        delay = 1 # default near-immediate toggle
        if self._power_toggle_protect:
            # use the socket countdown to toggle the power
            if turn_on:
                delay = self._power_on_delay
            else:
                delay = self._power_off_delay
        await self._async_set_socket_toggle_countdown(delay)

    async def async_turn_off(self, **kwargs):
        """Disable the dehumidifier controller, will force turn off the socket."""
        _LOGGER.warning("service turn off: %s", self._attr_unique_id)

        # dehumidifier off, socket off
        # check if we can retrieve a usable socket state
        cur_socket_state = await self._async_get_state(self._socket_entity_id)
        if cur_socket_state is None or cur_socket_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            _LOGGER.error(
                "service turn_off: %s failed, cannot get socket state %s",
                self._attr_unique_id, self._socket_entity_id
            )
            return
        # socket state retrieved, check if the socket is already off
        if cur_socket_state.state == STATE_OFF:
            _LOGGER.warning(
                "service turn_off: %s socket already off",
                self._attr_unique_id
            )
            return
        else:
            # turn the socket off
            await self._async_set_socket_state(False)

        self._attr_is_on = False
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs):
        """Enable the dehumidifier controller and optionally turn on the socket."""
        _LOGGER.warning("service turn on: %s", self._attr_unique_id)

        if self._attr_mode not in (MODE_HYGROSTAT_ON, MODE_HYGROSTAT_ONOFF):
            # direct socket power on: dehumidifier on, socket on
            # check if we can retrieve a usable socket state
            cur_socket_state = await self._async_get_state(self._socket_entity_id)
            if cur_socket_state is None or cur_socket_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                _LOGGER.warning(
                    "service turn_on: %s failed, cannot get socket state %s",
                    self._attr_unique_id,
                    self._socket_entity_id
                )
                return
            # socket state retrieved, check if the socket is already on
            if cur_socket_state.state == STATE_ON:
                _LOGGER.warning(
                    "service turn_on: %s socket already on",
                    self._attr_unique_id
                )
                return
            else:
                # turn the socket on
                await self._async_set_socket_state(True)

        self._attr_is_on = True
        self.async_write_ha_state()

    async def _async_update_sensor_state(self, state=None):
        """Update current humidity from the tracked sensor."""
        #_LOGGER.debug("update sensor state: %s", self._sensor_entity_id)
        if not self._sensor_entity_id:
            _LOGGER.debug("update sensor state failed: no sensor entity defined")
            return
        if state is None:
            cur_state = await self._async_get_state(self._sensor_entity_id)
            if cur_state is None or cur_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                _LOGGER.debug(
                    "update sensor state failed: %s cannot get current state",
                    self._sensor_entity_id
                )
                self._attr_current_humidity = None
                self.async_write_ha_state()
                return
            sensor_state = cur_state.state
        else:
            sensor_state = state.state

        try:
            self._attr_current_humidity = float(sensor_state)
            self.async_write_ha_state()
            if self._is_below_low_humidity:
                humidity_low = (float(self._attr_target_humidity) - float(self._tolerance_low))
                _LOGGER.warning("update sensor state: %s humidity below %.1f",
                    self._sensor_entity_id,
                    humidity_low
                )
                if self._attr_is_on and self._attr_mode in (MODE_HYGROSTAT_OFF, MODE_HYGROSTAT_ONOFF):
                    _LOGGER.warning("update sensor state: %s hygrostat triggered socket off",
                        self._sensor_entity_id
                    )
                    await self._async_set_socket_state(False)
            if self._is_above_high_humidity:
                humidity_high = (float(self._attr_target_humidity) + float(self._tolerance_high))
                _LOGGER.warning("update sensor state: %s humidity above %.1f",
                    self._sensor_entity_id,
                    humidity_high
                )
                if self._attr_is_on and self._attr_mode in (MODE_HYGROSTAT_ON, MODE_HYGROSTAT_ONOFF):
                    _LOGGER.warning("update sensor state: %s hygrostat triggered socket on",
                        self._sensor_entity_id)
                    await self._async_set_socket_state(True)

        except ValueError:
            _LOGGER.debug("update sensor state: %s invalid humidity=%s",
                self._sensor_entity_id,
                sensor_state
            )
            self._attr_current_humidity = None
            self.async_write_ha_state()

    async def _async_update_power_sensor_state(self, state=None):
        """Update current power wattage from power sensor."""
        #_LOGGER.debug("update power sensor state: %s", self._power_sensor_entity_id)
        if not self._power_sensor_entity_id:
            _LOGGER.debug("update power sensor state failed: no power sensor entity defined")
            return
        if state is None:
            cur_state = await self._async_get_state(self._power_sensor_entity_id)
            if cur_state is None or cur_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                _LOGGER.debug(
                    "update power sensor state failed: %s cannot get current state",
                    self._power_sensor_entity_id
                )
                self._current_power = None
                self.async_write_ha_state()
                return
            power_sensor_state = cur_state.state
        else:
            power_sensor_state = state.state

        try:
            _LOGGER.debug("update power sensor state: %s power=%s",
                self._power_sensor_entity_id,
                self._current_power
            )
            self._current_power = float(power_sensor_state)
            self.async_write_ha_state()
            #if self._is_low_power_standby:
            #    #await asyncio.sleep(self._tank_full_grace_period)
            #    await self._async_check_tank_full()

        except ValueError:
            _LOGGER.debug("update power sensor state: %s invalid power=%s",
                self._power_sensor_entity_id,
                power_sensor_state
            )
            self._current_power = None
            self.async_write_ha_state()

    async def _async_update_power_toggle_countdown_state(self, state=None):
        """Update current power wattage from power sensor."""
        #_LOGGER.debug("update power toggle countdown state: %s", self._power_toggle_countdown_entity_id)
        if not self._power_toggle_countdown_entity_id:
            _LOGGER.debug("update power toggle countdown state failed: no power toggle countdown entity defined")
            return
        if state is None:
            cur_state = await self._async_get_state(self._power_toggle_countdown_entity_id)
            if cur_state is None or cur_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                _LOGGER.debug(
                    "update power toggle countdown state failed: %s cannot get current state",
                    self._power_toggle_countdown_entity_id
                )
                self._power_toggle_countdown = None
                self.async_write_ha_state()
                return
            countdown_state = cur_state.state
        else:
            countdown_state = state.state

        try:
            self._power_toggle_countdown = int(countdown_state)
            if self._power_toggle_countdown > 0:
                _LOGGER.warning("update power toggle countdown state: %s countdown=%s",
                    self._power_toggle_countdown_entity_id,
                    self._power_toggle_countdown
                )
        except ValueError:
            _LOGGER.debug("update power toggle countdown state: %s invalid countdown=%s",
                self._power_toggle_countdown_entity_id,
                countdown_state
            )
            self._power_toggle_countdown = None
        finally:
            self.async_write_ha_state()

    async def _async_update_dehumidifier_state(self, socket_state):
        """Sync dehumidifer state to socket state."""
        if socket_state.state == STATE_ON:
            # dehumidifier state should be on, as long as the the socket is on.
            _LOGGER.debug(
                "sync dehumidifier state: %s set to %s",
                self.entity_id, socket_state.state
            )
            self._attr_is_on = True
            self.async_write_ha_state()
            return
        if socket_state.state == STATE_OFF:
            #if self._sensor_power_off:
            if self._attr_mode in (MODE_HYGROSTAT_ON, MODE_HYGROSTAT_ONOFF):
                # if hygrostat power on mode, don't update dehumidifier state to off.
                # i.e. keep it enabled
                _LOGGER.debug(
                    "sync dehumidifier state: %s hygrostat mode, no sync to %s",
                    self.entity_id, socket_state.state
                )
                return
            # power on mode is direct so sync dehumidifer state to off
            _LOGGER.debug(
                "sync dehumidifier state: %s set to %s",
                self.entity_id, socket_state.state
            )
            self._attr_is_on = False
            self.async_write_ha_state()
            return

    async def _async_check_tank_full(self, now):
        """Periodic tank full auto-off check."""
        self._last_tank_full_check =  dt_util.utcnow()
        self.async_write_ha_state()
        # check socket state first
        if (
            self._socket_active is None
            or self._socket_active in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        ):
            _LOGGER.warning(
                "check tank full: %s, cannot get socket state",
                self._attr_unique_id
            )
            return

        if self._socket_active != STATE_ON:
            _LOGGER.warning(
                "check tank full: %s, socket is off",
                self._attr_unique_id
            )
            return

        if not self._tank_full_auto_off:
            _LOGGER.warning(
                "check tank full: %s, auto-off not enabled",
                self._attr_unique_id
            )
            return

        ## grace period to allow power states to update, before checking tank
        #await asyncio.sleep(self._tank_full_grace_period)
        #await self._async_update_power_sensor_state()
        if self._is_low_power_standby:
            if self._tank_full_auto_off_tripped:
                _LOGGER.warning(
                    "check tank full: %s, tank is full, auto-off already tripped",
                    self._attr_unique_id
                )
                return
            else:
                _LOGGER.warning(
                    "check tank full: %s, tank is full, trigger socket auto-off",
                    self._attr_unique_id
                )
                self._tank_full_auto_off_tripped = True
                self.async_write_ha_state()
                # socket is on, toggle it off
                await self._async_set_socket_state(False)
        else:
            _LOGGER.warning(
                "check tank full: %s, tank is not full",
                self._attr_unique_id
            )

    async def _async_state_changed(self, event: Event[EventStateChangedData]) -> None:
        """Handle state changes."""
        entity_id = event.data["entity_id"]
        old_state = event.data["old_state"]
        new_state = event.data["new_state"]

        # handle socket state change
        if entity_id == self._socket_entity_id:
            if old_state is None and new_state is None:
                _LOGGER.debug("socket state change: %s no old/new state",
                    entity_id)
                return
            if old_state is None and new_state is not None:
                _LOGGER.debug("socket state change: %s init new state %s",
                    entity_id, new_state.state)
                if new_state.state == STATE_ON:
                    await self._async_set_socket_state(True)
                if new_state.state == STATE_OFF:
                    await self._async_set_socket_state(False)
                await self._async_update_power_sensor_state()
                await self._async_update_dehumidifier_state(new_state)
                return
            if old_state is not None and new_state is None:
                _LOGGER.debug("socket state change: %s unable to set new state",
                    entity_id)
                return
            if old_state is not None and new_state.state == old_state.state:
                _LOGGER.debug("socket state change: %s no change",
                    entity_id)
                await self._async_update_power_sensor_state()
                return
            if old_state is not None and new_state.state != old_state.state:
                if (
                    old_state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
                    and new_state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
                ):
                    _LOGGER.warning("socket state change: %s from %s to %s",
                        entity_id, old_state.state, new_state.state)
                await self._async_update_dehumidifier_state(new_state)
                if new_state.state == STATE_ON:
                    now = dt_util.utcnow()
                    if old_state.state == STATE_OFF:
                        self._last_socket_on = now
                    if self._last_socket_off:
                        elapsed = now - self._last_socket_off
                        if elapsed is not None:
                            self._socket_off_duration = elapsed.total_seconds()
                    self.async_write_ha_state()
                    await self._async_set_socket_state(True)
                    # check tank when socket is turned on
                    #await asyncio.sleep(self._tank_full_grace_period)
                    #await self._async_update_power_sensor_state()
                    #await self._async_check_tank_full()
                if new_state.state == STATE_OFF:
                    now = dt_util.utcnow()
                    if old_state.state == STATE_ON:
                        self._last_socket_off = now
                    if self._last_socket_on:
                        elapsed = now - self._last_socket_on
                        if elapsed is not None:
                            self._socket_on_duration = elapsed.total_seconds()
                    self.async_write_ha_state()
                    await self._async_set_socket_state(False)
                return

        # handle sensor state change
        if self._sensor_entity_id and entity_id == self._sensor_entity_id:
            if old_state is None and new_state is None:
                _LOGGER.debug("sensor state change: %s no old/new state",
                    entity_id)
                return
            if old_state is None and new_state is not None:
                _LOGGER.debug("sensor state change: %s init new state %s",
                    entity_id, new_state.state)
                await self._async_update_sensor_state(new_state)
                return
            if old_state is not None and new_state is None:
                _LOGGER.debug("sensor state change: %s unable to set new state",
                    entity_id)
                return
            if old_state is not None and new_state == old_state:
                _LOGGER.debug("sensor state change: %s no change",
                    entity_id)
                return
            if old_state is not None and new_state != old_state:
                if (
                    old_state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
                    and new_state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
                ):
                    _LOGGER.debug("sensor state change: %s from %s to %s",
                        entity_id, old_state.state, new_state.state)
                await self._async_update_sensor_state(new_state)
                return

        # handle power sensor state change
        if self._power_sensor_entity_id and entity_id == self._power_sensor_entity_id:
            if old_state is None and new_state is None:
                _LOGGER.debug("power sensor state change: %s no old/new state", entity_id)
                return
            if old_state is None and new_state is not None:
                _LOGGER.debug("power sensor state change: %s init new state %s",
                    entity_id, new_state.state)
                await self._async_update_power_sensor_state(new_state)
                return
            if old_state is not None and new_state is None:
                _LOGGER.debug("power sensor state change: %s unable to set new state",
                    entity_id)
                return
            if old_state is not None and new_state == old_state:
                _LOGGER.debug("power sensor state change: %s no change",
                    entity_id)
                await self._async_update_power_sensor_state(new_state)
                return
            if old_state is not None and new_state != old_state:
                if (
                    old_state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
                    and new_state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
                ):
                    _LOGGER.debug("power sensor state change: %s from %s to %s",
                        entity_id, old_state.state, new_state.state)
                await self._async_update_power_sensor_state(new_state)
                return

        # handle socket power toggle countdown state change
        if self._power_toggle_countdown_entity_id and entity_id == self._power_toggle_countdown_entity_id:
            #domain = "number"
            #domain_services = self.hass.services.async_services().get(domain, {})
            #service_names = list(domain_services.keys())
            #_LOGGER.warning("socket services: %s", service_names)
            # handle socket countdown state change
            if old_state is None and new_state is None:
                _LOGGER.debug("socket countdown change: %s no old/new state", entity_id)
                return
            if old_state is None and new_state is not None:
                _LOGGER.debug("socket countdown change: %s init new state %s",
                    entity_id, new_state.state)
                await self._async_update_power_toggle_countdown_state(new_state)
                return
            if old_state is not None and new_state is None:
                _LOGGER.debug("socket countdown change: %s unable to set new state",
                    entity_id)
                return
            if old_state is not None and new_state == old_state:
                _LOGGER.debug("socket countdown change: %s no change", entity_id)
                return
            if old_state is not None and new_state != old_state:
                if (
                    old_state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
                    and new_state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
                ):
                    _LOGGER.warning("socket countdown change: %s from %s to %s",
                        entity_id, old_state.state, new_state.state)
                await self._async_update_power_toggle_countdown_state(new_state)
                return

        #self.hass.async_create_task(self._async_control_dehumidifier())
        self.async_write_ha_state()

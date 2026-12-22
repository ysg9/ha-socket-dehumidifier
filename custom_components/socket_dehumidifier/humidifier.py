"""Support for a dehumidifier wrapping a switch (power socket) entity."""
from datetime import datetime, timedelta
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
)
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

CONF_SOCKET_ENTITY_ID = "socket_entity_id"
CONF_SENSOR_ENTITY_ID = "sensor_entity_id"
CONF_TARGET_HUMIDITY = "target_humidity"
CONF_MIN_HUMIDITY = "min_humidity"
CONF_MAX_HUMIDITY = "max_humidity"
CONF_TOLERANCE = "tolerance"

DEFAULT_NAME = "Socket Dehumidifier"
DEFAULT_TARGET_HUMIDITY = 50
DEFAULT_MIN_HUMIDITY = 30
DEFAULT_MAX_HUMIDITY = 80
DEFAULT_TOLERANCE = 2.0

PLATFORM_SCHEMA = PLATFORM_SCHEMA.extend(
    {
        vol.Required(CONF_SOCKET_ENTITY_ID): cv.entity_id,
        vol.Optional(CONF_SENSOR_ENTITY_ID): cv.entity_id,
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
                target_humidity=config.get(CONF_TARGET_HUMIDITY),
                min_humidity=config.get(CONF_MIN_HUMIDITY),
                max_humidity=config.get(CONF_MAX_HUMIDITY),
                tolerance=config.get(CONF_TOLERANCE),
            )
        ]
    )


class SocketDehumidifier(HumidifierEntity, RestoreEntity):
    """Representation of a dehumidifier controlled via a smart socket."""

    _attr_device_class = HumidifierDeviceClass.DEHUMIDIFIER
    _attr_supported_features = HumidifierEntityFeature(0)

    def __init__(
        self, hass,
        name,
        unique_id,
        socket_entity_id,
        sensor_entity_id,
        target_humidity,
        min_humidity,
        max_humidity,
        tolerance,
    ):
        """Initialize the dehumidifier."""
        #_LOGGER.warning("init dehumidifier")
        self._attr_name = name
        self._attr_unique_id = unique_id
        self._attr_socket_entity_id = socket_entity_id
        self._attr_sensor_entity_id = sensor_entity_id
        self._target_humidity = target_humidity
        self._min_humidity = min_humidity
        self._max_humidity = max_humidity
        self._tolerance = tolerance

        self._is_on = False
        self._socket_available = False
        self._sensor_available = False
        self._current_humidity = None
        self._socket_active = False
        self._last_toggle_time = None

    async def async_added_to_hass(self):
        """Run when entity is added to Home Assistant."""
        await super().async_added_to_hass()
        #_LOGGER.warning(f"async_added_to_hass {self} {self._attr_name} {SocketDehumidifier._attr_supported_features}")

        # track the MQTT entities to wait for them to initialize
        entities_to_track = [self._attr_socket_entity_id]
        if self._attr_sensor_entity_id:
            entities_to_track.append(self._attr_sensor_entity_id)
        # register callback and react to state changes
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, entities_to_track, self._async_state_changed
            )
        )

        if (last_state := await self.async_get_last_state()) is not None:
            self._is_on = last_state.state == STATE_ON
            if (saved_target := last_state.attributes.get("target_humidity")) is not None:
                self._target_humidity = int(saved_target)

        #if self._attr_socket_entity_id:
        #    async_track_state_change_event(
        #        self.hass,
        #        self._attr_socket_entity_id,
        #        self._async_socket_state_changed
        #    )
        #    await self._async_update_socket_state()

        #if self._attr_sensor_entity_id:
        #    async_track_state_change_event(
        #        self.hass,
        #        self._attr_sensor_entity_id,
        #        self._async_sensor_state_changed
        #    )
        #    await self._async_update_sensor_state()

    @property
    def is_on(self):
        """Return true if device is on."""
        return self._is_on

    @property
    def target_humidity(self):
        """Return the target humidity."""
        return self._target_humidity

    @property
    def min_humidity(self):
        """Return the min humidity."""
        return self._min_humidity
        
    @property
    def max_humidity(self):
        """Return the max humidity."""
        return self._max_humidity

    @property
    def tolerance(self):
        """Return the humidity tolerance value."""
        return self._tolerance

    @property
    def current_humidity(self):
        """Return the current humidity."""
        return self._current_humidity

    @property
    def socket_active(self):
        """Return the socket active state."""
        return self._socket_active

    @property
    def last_toggle_time(self):
        """Return the last toggle time."""
        return self._last_toggle_time

    @property
    def extra_state_attributes(self):
        """Platform specific attributes."""
        return {
            'target_humidity': self._target_humidity,
            'min_humidity': self._min_humidity,
            'max_humidity': self._max_humidity,
            'tolerance': self._tolerance,
            'current_humidity': self._current_humidity,
            'last_toggle_time': self._last_toggle_time
        }


    async def async_set_humidity(self, humidity):
        """Set new target humidity."""
        if humidity is None:
            return
        if humidity < self._min_humidity or humidity > self._max_humidity:
            _LOGGER.warning("The target humidity value is out of min/max range")
            return
        self._attr_target_humidity = humidity
        #await self._async_control_dehumidifier()
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs):
        """Disable the dehumidifier controller and turn off the socket."""
        self._is_on = False
        #await self._async_control_dehumidifier(force_off=True)
        #await self._async_set_socket(False, bypass_lock=True)
        #await self._async_set_socket(False)
        _LOGGER.warning("%s: turn off", self._attr_unique_id)
        await self._async_update_socket_state(state=STATE_OFF)
        self.async_write_ha_state()

    async def async_turn_on(self, **kwargs):
        """Enable the dehumidifier controller."""
        self._is_on = True
        #await self._async_control_dehumidifier()
        #await self._async_set_socket(True)
        _LOGGER.warning("%s: turn on", self._attr_unique_id)
        await self._async_update_socket_state(state=STATE_ON)
        self.async_write_ha_state()

    @callback
    async def _async_update_socket_state(self, state=None):
        """Update socket state."""
        if state is None:
            cur_state = self.hass.states.get(self._attr_socket_entity_id)
            if cur_state is None or cur_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                return
            socket_state = cur_state
        else:
            socket_state = state

        if self._socket_active != socket_state.state:
            # toggle the socket
            service = SERVICE_TURN_ON if socket_state==STATE_ON else SERVICE_TURN_OFF
            _LOGGER.warning("update socket state: %s toggle socket to %s",
                self._attr_unique_id,
                socket_state.state
            )
            await self.hass.services.async_call(
                domain="switch",
                service=service,
                service_data={"entity_id": self._attr_socket_entity_id},
                blocking=False,
            )
            self._socket_active = socket_state.state
            self._last_toggle_time = dt_util.utcnow()
        else:
            _LOGGER.warning("update socket state: %s no change %s",
                self._attr_unique_id,
                socket_state.state
            )
            if self._last_toggle_time is None:
                self._last_toggle_time = socket_state.last_changed

    @callback
    async def _async_update_sensor_state(self, state=None):
        """Update current humidity from the tracked sensor."""
        if state is None:
            cur_state = self.hass.states.get(self._attr_sensor_entity_id)
            if cur_state is None or cur_state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                _LOGGER.warning("update sensor state failed: cannot get state")
                return
            sensor_state = cur_state
        else:
            sensor_state = state

        try:
            self._current_humidity = float(sensor_state.state)
            _LOGGER.warning("update sensor state: %s humidity=%s",
                self._attr_sensor_entity_id,
                self._current_humidity
            )
        except ValueError:
            self._current_humidity = None
            _LOGGER.warning("update sendor state: %s invalid humidity=%s",
                self._attr_sensor_entity_id,
                sensor_state.state
            )

    @callback
    async def _async_state_changed(self, event: Event[EventStateChangedData]) -> None:
        """Handle state changes."""
        entity_id = event.data["entity_id"]
        if entity_id == self._attr_socket_entity_id:
            state = self.hass.states.get(entity_id)
            if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                self._socket_available = False
                return
            self._socket_available = True
            _LOGGER.warning(f"state changed: {entity_id} to {state.state}")
            await self._async_update_socket_state(state)
        elif self._attr_sensor_entity_id and entity_id == self._attr_sensor_entity_id:
            state = self.hass.states.get(entity_id)
            if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                self._sensor_available = False
                return
            self._sensor_available = True
            _LOGGER.warning(f"state changed: {entity_id} to {state.state}")
            await self._async_update_sensor_state(state)

        #self.hass.async_create_task(self._async_control_dehumidifier())
        self.async_write_ha_state()


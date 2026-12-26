"""Constants for the Anthias integration."""

from datetime import timedelta

from homeassistant.const import CONF_HOST

__all__ = ["CONF_HOST"]

DOMAIN = "anthias"

CONF_API_TOKEN = "api_token"
CONF_VERIFY_SSL = "verify_ssl"
DEFAULT_VERIFY_SSL = False

UPDATE_INTERVAL = timedelta(seconds=30)

OVERRIDE_ON_TIME = "09:00"
OVERRIDE_OFF_TIME = "09:01"
OVERRIDE_DAYS = "0,1,2,3,4,5,6"

STORAGE_VERSION = 1

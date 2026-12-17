"""Constants for the MMS Essensbestellung integration."""

from datetime import timedelta

DOMAIN = "mms_essen"
CONF_MANDANT_ID = "mandant_id"
DEFAULT_MANDANT_ID = "105008-boerdekueche"
UPDATE_INTERVAL = timedelta(minutes=30)
WINDOW_DAYS = 28
MAX_SERVICE_DAYS = 62

SERVICE_ORDER = "order"
SERVICE_CANCEL = "cancel"
ATTR_CONFIG_ENTRY_ID = "config_entry_id"
ATTR_START_DATE = "start_date"
ATTR_END_DATE = "end_date"
ATTR_MENUS = "menus"
ATTR_SKIP_LATE = "skip_late"
CONF_BASE_URL = "base_url"  # hidden, for tests / other proxies

# repairs
ISSUE_API_CHANGED = "api_changed"
ISSUE_UNREACHABLE = "unreachable"
UNREACHABLE_ISSUE_AFTER = 6  # failed updates in a row (= 3 h)
ISSUE_TRACKER_URL = "https://github.com/LucasRll/ha-mms-essen/issues"

# Changelog

## 0.2.0

- Repair issue when the server returns data in an unexpected format (likely API change),
  also raised when an order change cannot be verified
- Repair issue after 6 failed updates in a row (server unreachable for ~3 h)
- Issues are cleared automatically after the next successful update and when the entry is removed
- Diagnostics download with personal data redacted, including the last raw API responses

## 0.1.0

- Initial release: config flow, switches, calendar, sensors, order/cancel actions

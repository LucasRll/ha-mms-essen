# MMS Essensbestellung (Kita/Schule) for Home Assistant

Custom integration to order and cancel kindergarten or school meals from Home Assistant.

It talks to the backend of the **RCS-MMS "Mobiler MenüService"** web ordering app, which many German caterers use
(for example [bestellung-boerdekueche-md.de](https://bestellung-boerdekueche-md.de/)). The API is not
official. It was reverse engineered from the web app and may break when the vendor changes it.

## Features

- **Switches** per menu (e.g. *Frühstück*, *variables Menü*, *Vesper*): order or cancel that menu for the
  next delivery day that can still be changed. Attributes show date, menu text, price and deadlines.
- **Calendar** with ordered meals and closure periods (e.g. "Kita geschlossen").
- **Sensors**: ordered today, menu today, menu on the next delivery day, next meal day,
  next order deadline, total of upcoming orders.
- **Actions** `mms_essen.order` and `mms_essen.cancel` for a single day or a date range, with response data.
  Weekends and closure days are skipped. Deadlines are checked before anything is sent.
- Every change is validated by the server first and verified afterwards.
- **Allergens, ingredients and additives in plain text**: codes in menu texts like `(a1,d,g,3`
  are decoded (e.g. *Gluten (Weizen), Fisch, Milch, mit Farbstoff*) and removed from the displayed text.
  They are available as attributes `allergens`, `ingredients` and `additives` on the menu sensors and
  switches, and in the calendar event description. The code tables are in `codes.py`.
- **Repairs**: if the server answers in an unexpected format (API changed) or is unreachable for 3 hours,
  Home Assistant shows a message under *Settings → Repairs*. It disappears once updates work again.
- **Diagnostics download** with personal data (names, IDs, contact and bank data, password) removed.

## Installation

1. HACS → three dots → *Custom repositories* → add `https://github.com/LucasRll/ha-mms-essen`, category *Integration*.
2. Install *MMS Essensbestellung*, restart Home Assistant.
3. *Settings → Devices & services → Add integration → MMS Essensbestellung*.

Manual: copy `custom_components/mms_essen` into your `config/custom_components` folder.

## Configuration

| Field | Description |
| --- | --- |
| Mandant ID | Caterer ID. Bördeküche Magdeburg: `105008-boerdekueche`. For other caterers open `https://<ordering-site>/assets/enviroment.config.json` and use `mandant_id`. |
| Login | Customer number / login of the ordering site |
| Password | Password of the ordering site |

The password is stored in the Home Assistant config entry like in any other integration.

## Actions

```yaml
# Cancel all meals tomorrow (e.g. child is sick)
action: mms_essen.cancel
data:
  start_date: "{{ (now() + timedelta(days=1)).date() }}"

# Order only Vesper for a whole week
action: mms_essen.order
data:
  start_date: "2027-01-11"
  end_date: "2027-01-15"
  menus: [vesper]
```

| Field | Description |
| --- | --- |
| `start_date` | First day (required) |
| `end_date` | Last day, defaults to `start_date`, max. 62 days |
| `menus` | Menu slugs (`fruhstuck`, `variables_menu`, `vesper`) or names. Empty = all menus |
| `skip_late` | Skip days past the deadline instead of failing (default `false`) |
| `config_entry_id` | Only needed with more than one account |

The response lists `changed` and `skipped` days.

### Example automation: cancel when the kid is marked sick

```yaml
automation:
  - alias: "Kita-Essen abbestellen wenn krank"
    triggers:
      - trigger: state
        entity_id: input_boolean.kind_krank
        to: "on"
    actions:
      - action: mms_essen.cancel
        data:
          start_date: "{{ now().date() }}"
          end_date: "{{ (now() + timedelta(days=2)).date() }}"
          skip_late: true
        response_variable: result
      - action: notify.mobile_app_phone
        data:
          message: "Abbestellt: {{ result.changed | map(attribute='date') | unique | join(', ') }}"
```

## How the API works

All calls are JSON `POST`s to `https://proxy.mms-rcs.de/{login|public|call}` with
`{"command": ..., "client": "web", "parameter": {...}, "token": ...}`.

| Command | Purpose |
| --- | --- |
| `kunde/LoginAPI_1_5_1` | Login (`mandantId`, `login`, `passwd`), returns JWT (~6 min, renewed with every response) |
| `speiseplan/zeitraum` | Date range with a menu plan (public) |
| `speiseplan/kundeAPI_1_5_1` | Menu plan with prices and deadlines |
| `bestellungen/getAPI_1_5` | Current orders (`mengeAlt`) |
| `bestellungen/validate` / `bestellungen/commit` | Change orders: same payload as `getAPI_1_5`, with `mengeNeu` set |

## Reporting problems

Open an [issue](https://github.com/LucasRll/ha-mms-essen/issues) and attach the diagnostics:
*Settings → Devices & services → MMS Essensbestellung → ⋮ → Download diagnostics*.
It contains the menu plan and the last raw server responses, which is usually enough to adapt to API changes.

## Development

```bash
pip install pytest-homeassistant-custom-component
pytest tests
```

Tests replay anonymized responses captured from the real web app.

## Disclaimer

Not affiliated with RCS-MMS or any caterer. Use at your own risk and check the caterer's terms of use.
Orders placed by this integration are binding and will be billed.

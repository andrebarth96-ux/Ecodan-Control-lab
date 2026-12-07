# Ecodan Control Lab · 0.3.0 (experimental)

Local, read-only Home Assistant custom integration for CN105/MQTT telemetry. Records five-second HA-state snapshots, maintains a seven-day SQLite history, stores stop candidates with pre/post context, estimates a lower observed frequency reference and exposes a hypothesis-only shadow mode. No commands to the heat pump, firmware changes, or cloud upload. The observed frequency reference is not a hardware minimum. A five-second snapshot is not a new independent FTC measurement.

## Install

- Home Assistant 2026.11+: Settings → Marketplace → Add from link → GitHub repository URL → Install.
- Earlier compatible HA releases: HACS → Custom repositories → GitHub repository URL, category Integration → Download. Restart if requested.
- Settings → Devices & services → Add integration → Ecodan Control Lab. The default sensor prefix is `sensor.ecodan_ashp_`; a single matching bridge prefix is suggested automatically. Optional: select the independent power sensor. No YAML setup required. Offline bridges are allowed.
- If upgrading from experimental 0.2.0, remove the old `ecodan_control_lab: {}` YAML key and restart. Add the integration via the UI. The SQLite database is retained. The recorder starts only after the config entry is added.
- Manual alternative: copy `custom_components/ecodan_control_lab` to `/config/custom_components/`, restart HA, then add it via the UI.

## Status and data

`sensor.ecodan_control_lab_status` reports `starting`, `offline`, `waiting_fresh_data`, `recording`, or `error`. Core telemetry must be fresh after reconnect. The admin-only websocket command `ecodan_control_lab/export` accepts `hours: 1` or `6`. The standalone integration does not install or modify any private dashboard. Integration removal stops sampling and preserves the local database.

## Testing

Run `python -m unittest -q test_engine.py`. Experimental integration; HA runtime and Marketplace installation have not yet been verified. Target HA baseline 2026.2+. No private Home Studio files or unique household sensor identifiers are included.

# home-assistant-config

The live [Home Assistant](https://www.home-assistant.io/) configuration for my apartment, exported
nightly by [`github_export/export.py`](github_export/export.py), which runs inside HA itself.
Secrets, webhook IDs and the home location are stripped on export.

- `automations.yaml`, `scripts.yaml`, `scenes.yaml`: everything built in the UI, including:
  - presence-aware room lighting
  - a smart button and a rotary-knob light control (the knob runs custom ESP32 firmware)
  - holiday automations
  - a light-effects engine (`script.fx_*`) that snapshots bulbs, runs rainbow, spooky or holiday
    patterns per room, and restores everything afterwards
- `dashboards/`: Lovelace dashboards (JSON from `.storage`)
- `helpers/`: input_select / input_boolean / etc. helpers
- `packages/`, `mqtt.yaml`, `templates.yaml`: YAML-defined MQTT devices and template sensors

Devices: Zigbee via ZHA, hand-written Arduino/ESP firmware over MQTT
([embedded-projects](https://github.com/dmzickus/embedded-projects)), and Alexa for voice.
The rest of the homelab: [homelab](https://github.com/dmzickus/homelab).

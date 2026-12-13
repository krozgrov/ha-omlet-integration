[![GitHub release](https://img.shields.io/github/release/krozgrov/ha-omlet-integration.svg)](https://github.com/krozgrov/ha-omlet-integration/releases)
[![GitHub stars](https://img.shields.io/github/stars/krozgrov/ha-omlet-integration.svg)](https://github.com/krozgrov/ha-omlet-integration/stargazers)
![GitHub License](https://img.shields.io/github/license/krozgrov/ha-omlet-integration)

# Omlet Smart Chicken Coop Integration for Home Assistant

An integration for Home Assistant that connects your Omlet Smart Coop devices—including the Smart Automatic Chicken Coop Door, Smart Coop Fan, and Smart No Waste Chicken Feeder—enabling monitoring and control directly from Home Assistant using the official Omlet API.

---

## Sponsor

If you find this integration useful, consider supporting development:

<a href="https://www.buymeacoffee.com/krozgrov" target="_blank"><img src="https://cdn.buymeacoffee.com/buttons/v2/default-yellow.png" alt="Buy Me A Coffee" style="height: 60px !important;width: 217px !important;"></a>

---

## 2026.12.13b1 – Webhook acknowledgments (beta)

- The receiver returns an empty HTTP 200 even when it ignores a delivery. Only valid requests schedule a refresh.
- Nested events use the outer JSON token first. Debug logs show when a request arrives and how long the handler takes to prepare its response.
- Keep polling enabled during testing. A connection failure before delivery can still pause a webhook.

---

## 2026.12.04 – Smart Feeder schedules

- Use `omlet_smart_coop.update_feeder_schedule` to change the Smart Feeder mode, opening and closing times for slots 1–4, and light thresholds. Only supplied fields are changed.
- Eight diagnostic sensors show the configured opening and closing times for slots 1–4.
- Invalid settings are rejected before any devices are updated. Update failures are reported to the calling automation.
- Schedule updates and manual cover commands take effect at the feeder’s next check-in; they do not wake the feeder immediately.
- HACS, Hassfest, Ruff, and Prettier workflows now use read-only repository permissions.

Thanks to [@king-jam](https://github.com/king-jam) for [PR #22](https://github.com/krozgrov/ha-omlet-integration/pull/22) and testing with real hardware.

---

## 2026.08.02 – Long-term sensor statistics

- **Fixed**: Enable long-term statistics for battery level so future battery history remains available after Home Assistant purges detailed recorder history.
- **Changed**: Extend measurement statistics to fan temperature, fan humidity, Wi-Fi strength, door light level, feeder feed level, and feeder light level.
- **Note**: Previously purged history cannot be restored; Home Assistant retains future hourly minimum, maximum, and mean statistics.

---

# **Smart Door Features**

The Smart Automatic Chicken Coop Door includes:

- Open/close control
- Light control (if your Omlet setup supports it)
- Automatic detection of door state (open, closed, blocked)
- Light & ambient sensor readings
- Battery and Wi-Fi signal monitoring
- Webhook support for real-time state updates

### **Smart Door Screenshots**

| Door Controls | Device Details |
|---|---|
| ![](https://github.com/user-attachments/assets/76ad0dac-3198-4cbc-beb4-4022b8c24e25) | ![](https://github.com/user-attachments/assets/6977606f-8a54-491c-8a00-efdff07e8cff) |

---

# **Smart Fan Features**

The Smart Coop Fan exposes granular configuration and automation entities:

### **Fan Modes**

- **Manual** mode  
- **Time-based** mode (On/Off with per-slot fan speed)
- **Thermostatic** mode (Turn on/off based on temperature thresholds)

### **Entities Provided**

- Ambient temperature & humidity sensors  
- Fan state (on/off), mode, and speed  
- Time schedule entities (S1-1, S1-2, S1-3)  
- Thermostatic threshold & speed entities  
- Boost mode (if supported by your model)  
- Diagnostics entities (temperature, signal strength, battery, etc.)

---

## **Smart Fan Screenshots**

### Control, Configuration, and Diagnostics

| Fan Control & Sensors | Configuration Settings | Diagnostics |
|---|---|---|
| ![](https://github.com/user-attachments/assets/35ff5858-1859-4daa-aa2d-5c5a209cdae7) | ![](https://github.com/user-attachments/assets/caf649ca-f55b-4aa9-b18e-629254209845) | ![](https://github.com/user-attachments/assets/af98d638-3ba0-46fd-bc9d-9d34dbe09c2a) |

### Fan Modes, Actions, and Notifications

| Fan Mode View | Smart Fan Actions | Notifications |
|---|---|---|
| ![](https://github.com/user-attachments/assets/152ffe4e-a795-4f4d-8a99-dc7d64fc0a55) | ![](https://github.com/user-attachments/assets/1cb0983b-49d4-4dc7-be35-e75613e7fee0) | ![](https://github.com/user-attachments/assets/0240aba4-f831-4cf1-a4cf-c2ba295200b7) |

**Note:** This fan is designed to **ventilate** (air movement), not cool like an A/C.

---

# **Smart Feeder Features**

The Smart No Waste Chicken Feeder exposes:

- Open/close control (cover entity)
- Feed level, light level, fault/state, and mode sensors
- Last open/close timestamps
- Door open and close configuration (`omlet_smart_coop.update_feeder_schedule` action; applies at the next feeder check-in)
- Open/close time diagnostics for each schedule slot (1-4), grouped by slot

## **Smart Feeder Screenshots**

| Device (slot diagnostics) | Update Feeder Schedule action |
|---|---|
| ![](docs/feeder-device.png) | ![](docs/feeder-action.png) |

---

# **Installation**

## Prerequisites

1. A working Home Assistant installation.
2. An Omlet account with an API key (generate in Omlet account settings).

---

## Manual Installation

1. Download this repository as a ZIP.
2. Extract into:  
   `custom_components/omlet_smart_coop`
3. Restart Home Assistant.

---

## HACS Installation

1. Open **HACS** → **Integrations**.
2. Click the menu (⋮) → **Custom repositories**.
3. Add:  
   `https://github.com/krozgrov/ha-omlet-integration`  
   Category: **Integration**
4. Search for **Omlet Smart Coop** and install.
5. Restart Home Assistant.

---

# **Configuration**

## Setup

1. Go to **Settings → Devices & Services → Add Integration**
2. Search for **Omlet Smart Coop**
3. Enter your API key and polling interval

### Configuration Screenshots

| Initial Setup | Device Discovery |
|---|---|
| ![](https://github.com/user-attachments/assets/739eb66d-94af-430d-bf85-c28ba6825508) | ![](https://github.com/user-attachments/assets/371c9547-eb1d-4569-911a-b65d358fb1b7) |

---

# **API Details**

This integration uses the official [Omlet API](https://smart.omlet.com/developers/api#/).

### Endpoints Used
- `/device` – Retrieve device information  
- `/device/{deviceId}/action/{action}` – Trigger actions  
- `/device/{deviceId}/configuration` – Update device configuration  

---

# **Webhooks (Real-Time Updates)**

To avoid polling delays, enable webhooks:

1. Enable **webhooks** in the integration options  
2. (Optional) Set a `webhook_token`  
3. Integration shows a random webhook URL in a notification
4. Add this URL in the **Omlet Developer Portal → Manage Webhooks**

The Omlet Developer Portal must use a full URL that is publicly reachable from
Omlet's servers. Local-only URLs such as `/api/webhook/...`, `localhost`,
`.local` hostnames, or private LAN IP addresses will fail from Omlet even if
they work inside your home network.

### Webhook delivery and troubleshooting

The receiver returns an empty HTTP 200 for both accepted and ignored requests.
This prevents a token mismatch or malformed message from triggering delivery
retries solely because of the HTTP status. A successful delivery in the portal
does not confirm that Home Assistant updated an entity.

Set the same `webhook_token` in both places. For nested Omlet events, the
outer JSON token takes precedence over HTTP headers. Missing or incorrect
credentials when a token is configured, unreadable bodies, and invalid JSON
are ignored without refreshing devices.

Enable debug logging and look for `Received Omlet webhook`, then
`Accepted Omlet webhook` and `Scheduled Omlet webhook refresh`. Check
`Finished fetching OmletDataCoordinator` for the background refresh result.
A rejected token generates a warning. If there is no receipt log with debugging
enabled, save the portal error and timestamp before re-enabling delivery.
Keep polling enabled to recover device state after missed events or outages.

Modes:

- **Polling + Webhooks (default)**  
- **Webhooks only**: Enable “Disable polling” in options  
- **Polling only**: Disable webhooks

---

# License

MIT License – see [LICENSE](LICENSE) for details.

---

# Support

For issues or feature requests, open an issue:  
https://github.com/krozgrov/ha-omlet-integration/issues

To debug, enable:

```yaml
logger:
  default: warning
  logs:
    custom_components.omlet_smart_coop: debug
```

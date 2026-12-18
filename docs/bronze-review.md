# Omlet Bronze review

Reviewed against the [Home Assistant integration quality scale](https://contributors.home-assistant.io/core/quality-scale/rules/) on December 17, 2026. This is a self-assessment of the custom integration. Home Assistant determines Core inclusion and quality tiers.

## Verification

Run these commands in a Python 3.14 virtual environment from the repository root.

```sh
python -m pip install -r requirements.test.txt
python -m pytest --cov=custom_components/omlet_smart_coop --cov-report=term-missing --cov-precision=2 --cov-fail-under=95
python -m coverage report --include='*/omlet_smart_coop/config_flow.py' --fail-under=100
```

The [test suite](../tests/components/omlet_smart_coop/) exercises Home Assistant with simulated Omlet responses. It requires no API key or hardware. The 95% statement coverage threshold is a project goal. Bronze requires complete configuration flow coverage and recovery from errors.

## Open work

| Rule | Evidence and next step |
| --- | --- |
| brands | Verify or submit the icon and logo for the Core domain in [Home Assistant brands](https://github.com/home-assistant/brands). The custom integration has no bundled brand directory in this revision. |
| common-modules | Consolidate shared fan and device logic into the standard modules where practical. The integration already uses coordinator.py, entity.py and const.py. |
| docs-actions | Document the target, inputs, effects and examples for all 11 registered actions. services.yaml describes the UI, while the README covers only some actions. |
| docs-removal-instructions | Document removal, Omlet webhook cleanup and API key revocation for keys no longer used. |
| runtime-data | Replace the per-entry dictionaries in hass.data with typed ConfigEntry.runtime_data. Update platforms, diagnostics, actions and unload together. |
| unique-config-entry | The flow rejects the same API key twice. Verify whether the Omlet account has a stable identifier before claiming duplicate prevention across different keys for one account. |

## Implemented in this repository

| Rule | Evidence |
| --- | --- |
| action-setup | async_setup registers actions before a config entry loads. Tests cover actions without an entry. |
| appropriate-polling | Default polling is five minutes. Options override the setup value, with limits of 60 to 86,400 seconds and a webhook-only option. Confirm vendor rate limits before changing defaults. |
| config-flow | The manifest enables UI setup. The user flow validates the key and accepts an optional polling interval. |
| config-flow-test-coverage | CI requires 100% statement coverage of config_flow.py. Tests check retries in the same flow, unique IDs, duplicate aborts and options boundaries. |
| docs-high-level-description | The README introduces the door, fan and feeder and describes what each supports. |
| docs-installation-instructions | The README explains prerequisites, Marketplace, HACS, manual installation and setup. Core installation instructions would need a separate documentation contribution. |
| entity-event-setup | The command failure event subscribes in async_added_to_hass and registers cleanup with async_on_remove. |
| entity-unique-id | Entities use serial numbers with device ID fallback and a platform-specific suffix. Migration tests cover existing and duplicate registry entries. |
| has-entity-name | The platforms set has_entity_name and use translation keys. |
| test-before-configure | The user flow checks the key with the Omlet identity endpoint before creating an entry. |
| test-before-setup | The coordinator performs the first refresh before forwarding platforms. Tests verify retry on unavailable or invalid responses. |

## Rules with no applicable feature

| Rule | Reason |
| --- | --- |
| dependency-transparency | The manifest declares no additional requirements. The bundled HTTP client uses Home Assistant dependencies. A separate client package for Core would need its own license and public build review. |
| docs-conditions | No custom condition platform. |
| docs-triggers | No custom trigger platform. The README describes how to use the command failure event entity in automations. |

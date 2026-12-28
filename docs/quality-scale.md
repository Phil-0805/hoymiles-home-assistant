# Home Assistant Quality Scale audit for v0.6.3

This HACS integration uses the [Home Assistant Core rules](https://contributors.home-assistant.io/core/quality-scale/rules/) as a checklist. The statuses below are a project self-assessment.

| Tier | Status for v0.6.3 |
| --- | --- |
| Bronze | Setup, entity lifecycle and documentation are covered in the local audit. The Core brands rule still requires an upstream entry. |
| Silver | The local audit covers all ten rules, including reauthentication, unloading and per-module test coverage. |
| Gold | Automatic device additions and removal of stale devices are partially supported. The audit treats network discovery and address updates as inapplicable to this cloud-only integration. |
| Platinum | Asynchronous I/O and session injection are in place. Strict type checking covers 17 of 37 Python modules. |

Each tier requires the preceding tiers. These are engineering milestones for the HACS integration and do not assign an official Core tier.

## Bronze

| Rules | Evidence |
| --- | --- |
| `config-flow`, `config-flow-test-coverage` | UI setup, field descriptions and optional settings. The test suite checks login, manual and discovered station setup, duplicate prevention, reauthentication, reconfiguration and options. CI requires full line coverage for `config_flow.py`. |
| `test-before-configure`, `test-before-setup`, `unique-config-entry` | Setup validates access to the plant before creating the entry. Integration loading performs the first coordinator refresh before forwarding platforms. Concurrent setup flows reserve the same station across accounts. |
| `appropriate-polling` | [Request timing and retries](api-request-timing.md) and [user-facing intervals](../README.md#features). |
| `runtime-data`, `common-modules` | The typed config entry owns the coordinator. Platforms share entity, transport and settings logic. |
| `has-entity-name`, `entity-unique-id`, `entity-event-setup` | Platforms assign stable IDs, share a device-relative entity base and register entity listeners in the entity lifecycle. Platform-level discovery subscriptions are cleaned up with the config entry. |
| `dependency-transparency`, `brands` | The manifest pins the public `argon2-cffi` dependency. The HACS package contains [brand assets](../custom_components/hoymiles_home/brand/). As of 2026-12-28, `hoymiles_home` has no entry in `home-assistant/brands` under `core_integrations/`, which the [Core brands rule](https://contributors.home-assistant.io/core/quality-scale/brands/) requires. |
| `docs-high-level-description`, `docs-installation-instructions`, `docs-removal-instructions` | [README](../README.md) and [German README](../README.de.md). |
| `action-setup`, `docs-actions`, `docs-conditions`, `docs-triggers` | The integration defines no custom actions, conditions or triggers. Standard Home Assistant entity actions are documented alongside configuration and automation examples. |

## Silver

| Rules | Evidence |
| --- | --- |
| `config-entry-unloading`, `integration-owner` | The integration unloads its platforms, cancels background work and saves energy state. The manifest lists its maintainer. |
| `action-exceptions`, `entity-unavailable`, `log-when-unavailable` | Entity actions report validation and command failures. Availability uses freshness, applicability and connection checks. A retained output setting carries its original confirmation time. Live failure/recovery logs use fixed diagnostic details. |
| `parallel-updates` | Every platform declares the setting. The coordinator handles shared reads, settings managers serialize writes and the cloud runtime limits requests across each account. |
| `docs-configuration-parameters`, `docs-installation-parameters`, `reauthentication-flow` | The READMEs describe setup, profile-specific options and troubleshooting. Reauth validates the configured plant and updates the existing entry. |
| `test-coverage` | The CI matrix checks that every integration module has more than 95% line coverage. Additional tests cover malformed HiFlow readbacks and command failures without resending the write. |

## Gold

| Rules | Evidence or remaining work |
| --- | --- |
| `devices`, `diagnostics` | Entities use station or inverter registry devices as appropriate. Model and identity details depend on device metadata. Exports use fixed diagnostic fields and redact account/device data. |
| `docs-data-update`, `docs-examples`, `docs-known-limitations`, `docs-supported-devices`, `docs-supported-functions`, `docs-troubleshooting`, `docs-use-cases` | The [READMEs](../README.md) cover polling and freshness, supported setups, profile limitations, controls and a PV power automation. |
| `discovery`, `discovery-update-info` | The setup flow lists stations after account sign-in and stores their station ID. The integration validates and refreshes the cloud-provided Live URI. There is no local device address for Home Assistant to discover or update. [Discovery rule](https://contributors.home-assistant.io/core/quality-scale/discovery/), [address update rule](https://contributors.home-assistant.io/core/quality-scale/discovery-update-info/). |
| `dynamic-devices` | Installer and read-only Home PV plants check for new inverters at most hourly while Live is available. Home also requires stable identities for all previously reported inverters. The sensor platform adds new PV inputs through its coordinator listener. Home replacements, hybrid plants and write-enabled Home entries still require a reload after topology changes. [Home APK and scheduling](android-app-protocol.md#device-discovery-for-v063) |
| `stale-devices` | The Home Assistant device menu can remove an inverter owned by this entry when both the loaded and freshly read PV-only trees contain other validated inverters and omit the selected one. The registry performs the user-requested deletion. Hybrid plants and empty or ambiguous device trees still lack reliable removal evidence. |
| `entity-category`, `entity-device-class`, `entity-disabled-by-default` | Control and diagnostic entities use categories. Telemetry and compatible number controls use standard device classes, including battery SOC, watt output and timer duration. Raw battery status codes are disabled by default for new registry entries. Additional inverter detail, history and write controls are opt-in. |
| `entity-translations`, `exception-translations`, `icon-translations` | English and German strings cover entities and action exceptions. `icons.json` holds the custom icons. |
| `reconfiguration-flow` | The config entry menu can update account, password and app profile after validating access to the existing plant. The station and entity identities stay the same. |
| `repair-issues` | Installer and Enduser setup can raise one repair per entry. The Home-only response directs the user to Reconfigure. Confirmed interactive account flags direct the user to the required app step. Success or entry removal clears the repair. Reauthentication handles rejected credentials. Temporary outages use the normal availability and retry paths. |

## Platinum

The client uses asynchronous I/O (`async-dependency`) and receives the Home
Assistant-managed web session (`inject-websession`). Platform setup and
account/options flow entry points are typed. CI runs strict mypy on 17 modules
covering energy, URL validation, cloud protocol and request pacing, diagnostics,
device topology, telemetry decoders, and battery and PV polling.
Imports outside that set are skipped. The [strict typing rule](https://contributors.home-assistant.io/core/quality-scale/strict-typing/) remains open until the entire integration is checked in strict mode.

## v0.6.3 issue triage

| Topic | Status |
| --- | --- |
| [#47](https://github.com/Phil-0805/hoymiles-home-assistant/issues/47) · Enduser live outages | v0.6.2 includes the latest Enduser battery data and freshness changes. Awaiting a diagnostic during an outage on the current code, before reloading. |
| [#61](https://github.com/Phil-0805/hoymiles-home-assistant/issues/61) · HMS output limit | v0.6.2 already has a read-only station path for independently confirmed single-inverter PV sites with an unresolved model. It still requires a valid settings response. The original reporter stopped running the official beta, so that installation remains unverified. [Implementation details](issue-61-output-polling.md) |
| [#86](https://github.com/Phil-0805/hoymiles-home-assistant/issues/86) · HiFlow output limit | v0.6.2 already includes the separate 2–100% control with current capability checks. The report predates that path. Awaiting a retest on stable. |
| [#89](https://github.com/Phil-0805/hoymiles-home-assistant/discussions/89) · Enduser EPS | The web table exposes `inv_state`, now available as an opt-in experimental operating-mode sensor for one validated Enduser storage inverter. The cloud mode and active backup supply are separate measurements. Device confirmation is pending. [Web and APK findings](login-and-eps-review-0.6.3.md#enduser-grid-status-and-eps) |
| CodeQL password hash alert | Current manufacturer clients still dispatch legacy challenges. Removing the integration's corresponding branches requires evidence that affected accounts have migrated or an explicit decision to end compatibility. [APK and web findings](login-and-eps-review-0.6.3.md#login) |

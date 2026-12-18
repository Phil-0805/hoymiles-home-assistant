# Hoymiles Home architecture

This page describes the integration. The [decision records](architecture-decisions.md)
explain the design choices and review criteria.

## 1. Introduction and goals

The integration makes Hoymiles station telemetry available as Home Assistant
entities. The Home profile can also expose controls for supported equipment
when the operator enables them. Installer and Enduser provide monitoring.

| Stakeholder | What they need |
| --- | --- |
| Home Assistant users | Readable measurements, explicit availability and stable entity identities across updates |
| Users of optional controls | A verified target, predictable writes and meaningful confirmation |
| Maintainers and contributors | A clear place for profile-specific rules, observable failures and tests that reproduce behavior without hardware |

The most important qualities are correctness of published values, bounded
cloud traffic, compatibility with existing installs and readability of the
paths from Home Assistant to the cloud.

## 2. Constraints

- Home Assistant loads the integration in its Core process. Setup, reauthentication,
  entity registration, updates and unload follow the Home Assistant lifecycle.
- The integration depends on an unofficial cloud protocol. Supported routes,
  values and device identities require evidence for the specific profile or device.
- Older entries may have no saved profile. They default to Home. Registry
  migrations preserve supported entities and remove only the intended obsolete IDs.
- The tested version matrix lives in the [CI workflow](../.github/workflows/tests.yml).
  Local and CI tests use synthetic data. Hardware behavior needs device feedback.

## 3. Context and scope

Users configure an account and station through Home Assistant and see readings,
diagnostics and eligible controls there. The integration uses Hoymiles HTTPS
authentication and telemetry APIs. It relies on the vendor cloud for the
connection to the station. See the [C4 context and deployment boundaries](architecture-c4.md).

| Account profile | Station monitoring | Device features |
| --- | --- | --- |
| Home | Mobile station routes, with a specific web fallback for missing Live URI | Device discovery, applicable background telemetry and opt-in controls subject to capability checks |
| Installer | Web station routes and validated device tree | Read-only monitoring |
| Enduser | Enduser station discovery and metadata, then web Live and totals normalized for its station classification | Station-only monitoring. Device tree is optional for setup |

[Installer protocol](installer-app-protocol.md) · [Enduser protocol](enduser-app-protocol.md) · [Home login routing](login-routing-0.6.1.md)

## 4. Solution strategy

- Select station routes and the User-Agent when constructing the client.
  Keep profile-specific request and response rules close to the relevant
  API operation or parser.
- Share HTTP transport, request pacing and error handling across profiles.
  Keep their authentication sessions distinct within a shared account runtime.
- Treat the coordinator as the station's lifecycle and scheduling owner.
  Keep Live payload interpretation, energy calculation and entity presentation
  in modules that can be tested independently.
- Keep a feature's preflight, write and verification together when extracting
  code. A reader should be able to follow a normal operation from the HA entry
  point without tracing several forwarding layers.

See [ADR-001](architecture-decisions.md#adr-001--select-the-station-protocol-at-client-creation)
for profile selection and [ADR-004](architecture-decisions.md#adr-004--extract-the-home-command-protocol)
for the cutoff protocol boundary. [ADR-005](architecture-decisions.md#adr-005--keep-live-processing-in-core)
records how the Live pipeline fits within Home Assistant Core.

## 5. Building block view

The [C4 views](architecture-c4.md) show how these areas fit into Home Assistant
Core and document the Live path and shared account lifetime at code level.

| Area | Source | Responsibility |
| --- | --- | --- |
| Setup and lifecycle | [`config_flow.py`](../custom_components/hoymiles_home/config_flow.py), [`__init__.py`](../custom_components/hoymiles_home/__init__.py) | Select and verify account and station, construct the coordinator, register platforms and release resources on unload |
| Station orchestration | [`coordinator.py`](../custom_components/hoymiles_home/coordinator.py) | Poll Live and station totals, schedule slower reads, calculate daily totals with `energy.py` and own the operating-mode/reserve workflow |
| Cloud and profile protocols | [`api.py`](../custom_components/hoymiles_home/api.py), [`cloud_runtime.py`](../custom_components/hoymiles_home/cloud_runtime.py), [`enduser.py`](../custom_components/hoymiles_home/enduser.py) | Select routes, keep auth sessions and pace cloud requests. `enduser.py` normalizes Enduser payloads |
| Live payload interpretation | [`live_payload.py`](../custom_components/hoymiles_home/live_payload.py), [`cloud_json.py`](../custom_components/hoymiles_home/cloud_json.py) | Classify a bounded, unwrapped response as usable data, an Enduser wait or an unusable payload for the client's recovery policy |
| Home mobile commands | [`home_commands.py`](../custom_components/hoymiles_home/home_commands.py) | Build and interpret cutoff and output power commands and poll mobile station setting jobs through the client |
| Background telemetry | [`module_polling.py`](../custom_components/hoymiles_home/module_polling.py), [`battery_telemetry.py`](../custom_components/hoymiles_home/battery_telemetry.py), [`inverter.py`](../custom_components/hoymiles_home/inverter.py) | Poll charts and temperatures where applicable, track freshness and identify device topology |
| Settings and commands | [`device_settings.py`](../custom_components/hoymiles_home/device_settings.py), [`output_power.py`](../custom_components/hoymiles_home/output_power.py), [`sleep_controls.py`](../custom_components/hoymiles_home/sleep_controls.py), [`battery.py`](../custom_components/hoymiles_home/battery.py) | Manage heating, light/display, cutoffs, output and sleep/wake. `battery.py` supplies mode and reserve parsing and validation |
| HA entities and diagnostics | [`sensor.py`](../custom_components/hoymiles_home/sensor.py), [`entity.py`](../custom_components/hoymiles_home/entity.py), [`diagnostics.py`](../custom_components/hoymiles_home/diagnostics.py), [`device_migration.py`](../custom_components/hoymiles_home/device_migration.py) and the other entity platforms | Map data and controls to HA entities, preserve registry identities and export allowlisted diagnostics |

## 6. Runtime view

**Setup and partial startup.** The config flow authenticates and validates the
selection. On entry setup the integration obtains a shared account runtime,
resolves the station timezone, restores daily energy and refreshes the coordinator.
If Live has no usable address or measurements, the coordinator validates station
access independently before allowing partial setup. Enduser validates station
metadata, whereas Home and Installer check station-list membership in this
recovery path. [Partial startup](setup-without-live-uri.md)

**Live telemetry.** The coordinator requests Live data. The client resolves
the URI, fetches and unwraps the response, and passes it to the Live interpreter.
The interpreter applies profile-specific normalization and returns the outcome.
The client owns URI recovery and reports redacted diagnostics for failures.
HA entities read the coordinator's resulting state. Station totals,
charts, temperatures and settings have their own schedule and freshness rules.
During an Enduser wait without measurements, the coordinator keeps the Live
deadline while continuing to check when totals and background work are due.
[Live refresh sequence](architecture-c4.md#runtime-live-refresh)

**Home control.** The feature owner checks permissions and the target before
sending a change. Ordinary settings use a fresh read under the relevant lock
to preserve companion fields, one write when a change is needed, and bounded
readback. Sleep/wake verifies the controller through a fresh tree and checks
command status. [Settings sequence](architecture-c4.md#runtime-settings-change) ·
[Sleep/wake](battery-sleep-wake.md)

## 7. Deployment view

HACS or a manual ZIP installs the Python integration into
`custom_components/hoymiles_home` on the Home Assistant host. The integration
runs inside Core alongside its HA config entries, registries and local storage.
The browser uses the HA frontend. The integration makes outbound HTTPS requests
to Hoymiles. The Home Assistant host keeps the local energy counters and, when
enabled, the Recorder history.

GitHub Actions runs tests, HACS and Hassfest validation, then builds and uploads
the release ZIP. Stable publication also requires the private readiness record
for the exact version and commit. [Packaging](release-packaging.md) ·
[Release maintenance](release-maintenance.md)

## 8. Crosscutting concepts

- **Request limits.** Configured entries with identical credentials share at
  least one second between HTTP starts, at most two in-flight requests and
  server-directed pauses. These are client limits. Live follows the slower of
  three seconds and the server hint. Totals and background features retain
  their own cadence, cooldowns and bounded retries. [Request timing](api-request-timing.md)
- **Transport and diagnostics.** Cloud URL validation, narrow auth redirects,
  bounded JSON/binary parsing and profile-specific monitoring permissions apply
  at the transport boundary. Exported diagnostics use allowed fields and fixed
  classifications. Raw cloud payloads, settings and identifiers remain internal.
  [URL validation](../custom_components/hoymiles_home/security.py) ·
  [Cloud logging](../custom_components/hoymiles_home/cloud_logging.py)
- **Freshness and periods.** The coordinator distinguishes cloud fetch time and
  source sample time where available. Unavailable samples break local battery
  energy integration. Daily totals use the station timezone. History sampling
  publishes optional copies of available data without changing cloud polling.
  [Chart freshness](chart-progress-freshness.md) · [History sampling](history-sampling-usage.md)
- **Compatibility.** Keep capability checks and availability at the feature
  boundary. Preserve entity identities, saved options and storage format during
  refactors unless a documented migration is required.
- **Checks.** CI checks Python syntax, unused imports, undefined names and the
  structure of English and German translations. Capture a protocol regression
  using a failing synthetic test at the relevant boundary, then verify the
  correction through the affected Home Assistant entry point. Use
  `python -m unittest discover -s tests -v` and
  `python scripts/run_ha_tests.py` after installing the test requirements and
  target Core. The runner contains a narrow fixture import adapter for Core
  2026.11. The optional [Node-RED comparison](../scripts/compare_nodered_reference.py)
  can use a checksum-pinned local reference via `--reference-file`.

## 9. Architecture decisions

The [ADR log](architecture-decisions.md) records context, options and consequences
for the profile boundary, account runtime, write lifecycle and cutoff command
protocol. When a change alters a boundary or invariant, update the affected
diagram and record the rationale in the same PR.

## 10. Quality scenarios

| Scenario | Expected behavior | Where to verify |
| --- | --- | --- |
| Maintainer adds an Enduser response field | Profile-specific parsing stays traceable from the API method and the common transport remains reusable | [Enduser parser](../custom_components/hoymiles_home/enduser.py) and [profile tests](../tests/ha/test_enduser_profile.py) |
| Account is paused while multiple stations are polling | Shared requests respect the account pause and pacing | [Request budget tests](../tests/ha/test_request_budget.py) |
| Cloud omits Enduser battery direction with solar surplus | Publish charging only when the supported zero-grid balance checks pass. An unavailable sample breaks accumulation | [Enduser tests](../tests/ha/test_enduser_profile.py) |
| Live replies contain zero power, an Enduser wait, or a malformed field | Preserve the zero reading, honor a supported Enduser wait on the current URI, and apply the existing recovery path for malformed replies | [Interpreter tests](../tests/ha/test_live_payload.py) · [Request and recovery tests](../tests/ha/test_live_wait_regression.py) · [Enduser wait tests](../tests/ha/test_review_followup.py) |
| A setting changes during preflight, or confirmation times out | Reject an invalid target or mismatched readback. Recheck context before each confirmation read and keep the original write count at one | [Device settings tests](../tests/ha/test_device_settings.py) · [Output settings tests](../tests/ha/test_output_power.py) · [Readback regression tests](../tests/ha/test_review_followup.py) |

## 11. Risks and technical debt

- Vendor firmware and API responses vary. Cloud confirmation cannot establish
  physical effect, and a checked model or account does not prove wider support.
- Locks serialize related HA work. A simultaneous change in the vendor app can
  still race a read and write because the cloud offers no atomic update here.
- Additional Home command payloads live in `api.py`, and the coordinator owns
  some operating-mode and energy state. Evaluate further extractions around
  concrete feature paths. [ADR-004](architecture-decisions.md#adr-004--extract-the-home-command-protocol)

## 12. Glossary

| Term | Meaning |
| --- | --- |
| Account profile | Home, Installer or Enduser protocol selected during account setup |
| Station / SID | Hoymiles plant and its station identifier |
| Live URI / `dly` | Cloud address for live telemetry and the response's suggested polling delay |
| DC | Server-selected authentication data center code |
| Cutoffs / reserve SOC | Separate charge and discharge cutoff percentages / operating-mode reserve setting |
| Readback | A fresh read used to confirm settings after a write |

[arc42 template overview](https://arc42.org/overview/) · [C4 model](https://c4model.com/diagrams)

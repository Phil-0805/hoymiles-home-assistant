# Hoymiles S-Miles Home for Home Assistant

[![HACS Default](https://img.shields.io/badge/Marketplace%20%7C%20HACS-Default-orange)](https://github.com/hacs/default/blob/master/integration)
[![Release](https://img.shields.io/github/v/release/Phil-0805/hoymiles-home-assistant)](https://github.com/Phil-0805/hoymiles-home-assistant/releases/latest)
[![Last commit](https://img.shields.io/github/last-commit/Phil-0805/hoymiles-home-assistant/main?label=last%20commit%20%28main%29)](https://github.com/Phil-0805/hoymiles-home-assistant/commits/main)
[![Tests](https://img.shields.io/github/actions/workflow/status/Phil-0805/hoymiles-home-assistant/tests.yml?branch=main&label=tests%20%28main%29)](https://github.com/Phil-0805/hoymiles-home-assistant/actions/workflows/tests.yml)
[![HA tested](https://img.shields.io/badge/HA%20tested-2026.10.4%20%7C%202026.11.0-blue)](https://github.com/Phil-0805/hoymiles-home-assistant/actions/workflows/tests.yml)
[![Release downloads](https://img.shields.io/github/downloads/Phil-0805/hoymiles-home-assistant/total?label=release%20downloads)](https://github.com/Phil-0805/hoymiles-home-assistant/releases)
[![License MIT](https://img.shields.io/github/license/Phil-0805/hoymiles-home-assistant)](LICENSE)

**English** | [Deutsch](README.de.md)

Connect your **S-Miles Home** account to Home Assistant to monitor your solar
installation and supported battery settings through the Hoymiles cloud.
No Node-RED or MQTT broker is required. This is a community integration,
unaffiliated with Hoymiles, and officially listed in the HACS default catalog.

**v0.6.2** adds active battery heating status, six-input HMT monitoring,
optional history sampling and a percentage output limit for supported HiFlow 800
stations. Enduser stations gain more reliable battery direction and Live
availability during scheduled waits.

[What changed in v0.6.2](docs/release-0.6.2.md) · [Upgrade notes](#updating-to-062)

[Installation](#installation) · [Features](#features) · [Controls](#controls) ·
[Beta testing](#testing-beta-versions) · [Troubleshooting](#troubleshooting)

## Installation

1. Open HACS / Marketplace and search for **Hoymiles S-Miles Home**.
   It is in the default catalog; adding a custom repository is unnecessary.
2. Install the integration and restart Home Assistant.
3. Open **Settings → Devices & services → Add integration** and choose
   **Hoymiles S-Miles Home**.
4. Select the account type matching your official app, enter its email and
   password, then select your plant.
   For another plant, add the integration again.

If plant discovery is unavailable, enter the numeric station ID manually.
See [Finding your station ID](#finding-your-station-id). Updates do not require
recreating an existing integration or its entities.

Starting with v0.7.0b1, **Reconfigure** in the integration entry menu under
**Settings → Devices & services** lets you change the account, password or app
profile. The new account must have access to the same plant. Home Assistant
keeps the entry and its history. Available entities depend on the account
profile and device capabilities.

## Account profiles

**S-Miles Home, S-Miles Installer and S-Miles Enduser are different apps.**
Choose the matching profile; owning the plant does not determine the API family.

| Profile | Scope in v0.6.2 |
| --- | --- |
| Home | The features and optional controls below, where supplied by the installation |
| Installer — experimental, read only | Station live readings, energy totals and basic device identity/model; no Home controls, module charts or inverter detail telemetry |
| Enduser — experimental, read only | Station PV/storage monitoring and explicitly returned standard generation totals; no device-tree dependency, device controls, module charts or inverter detail telemetry |

Installer account access and Enduser setup have been reported working. Full
measurement coverage is not established for every installation. Several fields
on the reported HIS-6L-G3 Enduser installation may still be unavailable. The
latest report of intermittent dropouts is under investigation. See the
[Installer](docs/installer-app-protocol.md) and [Enduser](docs/enduser-app-protocol.md)
protocol scope and limits.

## Features

Availability depends on the device, firmware and cloud response.

| Area | Available features |
| --- | --- |
| Live data | PV, grid, home load and battery power; connectivity and battery SOC |
| Energy | Station energy totals where supplied; locally calculated daily battery charge/discharge and home-consumption energy |
| PV modules | Power, voltage and current from five-minute charts; selectable PV source |
| Battery | Mode, reserve SOC and read-only status diagnostics |
| Battery controls | Automatic temperature readings and separate charge/discharge cutoff settings |
| Device settings | Active heating status, automatic-heating permission, LED colour/brightness, display brightness and separate off delays |
| Output power | Watt control with complete cloud settings, percentage control for supported HiFlow 800 stations and read-only display for a confirmed single-inverter PV station with an unresolved model |
| Diagnostics | Login/connection error stages and reasons, plus attempted recovery when the mobile API supplies no live-server address |

Live polling follows Hoymiles' requested interval, with a minimum of three seconds;
station cloud totals are requested about once per minute. Home module charts and
battery temperatures refresh about every five minutes. Chart readings have their
own source times and are not seconds-current Live measurements.
Settings normally refresh every 30 minutes and have manual refresh buttons.
Transient settings-read failures receive at most two additional attempts, after
one and then three minutes. Authentication errors, rate limits and invalid
settings keep their normal handling. Cloud availability can affect all readings.

## Controls

Under **Settings → Devices & services → Hoymiles S-Miles Home → Configure**:

| Option | Effect |
| --- | --- |
| **Allow controls (battery mode, SOC and output power)** | Battery mode, reserve SOC, separate charge/discharge cutoffs and supported output-power settings |
| **Allow device controls (heating, light and display)** | Heating permission, LED and display settings |
| **Allow AC battery wake and sleep commands (beta)** | Two separate buttons for exactly one identified AC battery controller; Home profile |
| **Additional inverter telemetry** | Optional inverter temperature, frequency and AC voltage where available |
| **PV power source** | Automatic uses `pv2` when supplied and falls back to `pv`. Choose either cloud field explicitly only after comparing it with the app. A reported zero is a valid measurement. Available on Home and Installer. |
| **Flow direction** | Enduser only. Keep the default unless the app comparison shows reversed battery or grid readings. Choose the supported correction for that plant. |
| **Storage inverter operating status (experimental)** | Enduser only. Off by default. Reads the cloud-reported inverter operating mode for one supported storage inverter at most once per minute. Compare it with the S-Miles Cloud inverter table. [Details and limits](docs/login-and-eps-review-0.6.3.md#trying-the-beta-sensor) |
| **Station timezone** | Sets the local day boundary for daily energy and the dates used for chart requests. Defaults to the Home Assistant timezone. Choose the plant's local timezone if it differs. |
| **History sampling** | Defaults to Off. Select 10, 15, 30 or 60 seconds for the optional history sensors. See the [Recorder setup guide](docs/history-sampling-usage.md). |

Write controls are disabled by default. Changes read current settings first,
preserve related values and verify the result by readback. Check the app after
a change and avoid simultaneous app/HA edits.

The separately enabled [sleep/wake buttons](docs/battery-sleep-wake.md)
freshly validate the controller before sending one command
and confirming its cloud job status. They do not measure an ongoing sleep state.
The app warns that sleep stops energy input/output and can interrupt off-grid supply.

- **Reserve SOC and discharge cutoff are separate settings.** See
  [battery cutoff details](docs/battery-charge-limit.md).
- **Heating permission** allows automatic heating; it does not force heating or
  report heater activity. The separate **Battery heating active** sensor shows
  the heating state reported by the station. See
  [device settings](docs/device-settings.md).
- **Output power** requires explicit cloud limits. An unavailable control does
  not establish a device fault. This control does not raise the separately
  permitted maximum or change the grid-export limit. See
  [output-power details](docs/output-power-settings.md).

## Automation example

This automation creates a Home Assistant notification when measured PV power
first rises above 800 W and stays there for five minutes. Replace the example
entity ID with your plant's **PV power** sensor and adjust the threshold to
your installation.

```yaml
alias: Hoymiles PV production above 800 W
triggers:
  - trigger: numeric_state
    entity_id: sensor.hoymiles_pv_power
    above: 800
    for:
      minutes: 5
actions:
  - action: persistent_notification.create
    data:
      title: Hoymiles PV production
      message: Measured PV power has stayed above 800 W for five minutes.
```

In the automation editor, device controls use their normal Home Assistant
actions, such as **Number: Set value** and **Button: Press**. Available controls
and their opt-in settings are listed above.

With the experimental Enduser operating status enabled, a state trigger to
`off_grid` can notify you that the inverter reports island operation.
The sensor describes the reported operating mode. Active backup supply and
utility outages require separate signals.

## Device compatibility

Starting with v0.7.0b1, the integration checks for new inverters at most hourly
while Live data is available. This covers Installer and Home plants with a
validated device tree, including hybrid plants with unchanged storage.
Home can discover the first inverter when the existing gateway or repeater
remains in the tree. Replacements and removals require two matching scheduled
reads. Reload the Home entry after changing the storage configuration.

| Setup | Evidence so far |
| --- | --- |
| HMS-2000-4WB with HiBattery | Maintainer setup; model/PV readings and selected battery/device controls tested |
| Standalone HMS-2000-4WB | Daytime readings, overnight unavailability, retained 2000 W output setting and automatic sunrise recovery confirmed by a tester |
| HMS-800-2WB | Model and PV readings confirmed; battery/device settings can differ between installations |
| HiBattery 4020-X with one expansion battery | User confirmed selected PV source, temperatures, relay direction and battery commands in v0.5.1; [issue #9](https://github.com/Phil-0805/hoymiles-home-assistant/issues/9) |

These observations do not establish support for every setting or firmware.
The tests badge tracks `main`; the HA badge names versions covered by the current
test matrix, not a minimum HA version. Models use explicit device metadata;
otherwise the name remains generic. Missing values remain unavailable. Battery
entities only provide useful data when the installation has supported storage.
Daily calculated energy can have gaps during outages and is not a billing meter.

## Updating to 0.6.2

Install **v0.6.2** and restart Home Assistant Core. Keep existing config entries,
entity identities and control permissions. Beta testers can move directly to
Stable and disable prereleases if desired.

- The separate **Last inverter temperature** diagnostic entity is removed.
  Update dashboard/automation references to it. The normal temperature sensor
  remains and becomes unavailable when no sufficiently fresh measurement exists.
- Original chart sample times are preserved. Advancing delayed samples can stay
  usable between ordinary five-minute polls; frozen or old data still expires.
  Missing/stale power is not replaced with an inferred nighttime zero.
- A confirmed output setting may remain visible through an overnight outage.
  This is an in-memory setting, not a live measurement or a guarantee of physical
  output. After restart it must be read again. New commands still require fresh
  settings, limits, permission and confirmation.
- Installer and Enduser remain experimental read-only profiles within this
  stable integration release. Existing working Home entries need no profile change.

### Upgrading from versions before 0.6.0

Read the selected release's notes, install it and restart Home Assistant.
Keep existing config entries and entity identities.

- Battery mode sensor states use keys such as `self_consumption` and
  `time_of_use`, displayed in your language. Update templates that compare
  against the previous English sensor text. Command select values remain unchanged.
- The incorrectly mapped b2 charge-limit number and its sensor are removed.
  Automations using them need deliberate changes to use the separate app cutoffs.
- Battery temperatures no longer require their previous opt-in. Additional
  inverter telemetry remains optional.
- The obsolete **Maximum power setting (raw)** sensor is removed. Update any
  dashboards or automations referencing it; the output-power control remains.

## Testing beta versions

Stable is recommended for everyday use; betas remain available for volunteers.
Read the selected version's [release notes](https://github.com/Phil-0805/hoymiles-home-assistant/releases)
and create a backup before testing.

- **HA 2026.11+ / Marketplace:** Open **Settings → Devices & services → Marketplace**
  and the device page for this repository. Enable the disabled **Pre-release**
  switch entity, then turn it on. Install the offered beta, or use **Install
  another version** on the repository page to select an available prerelease.
- **HA 2026.10 or older / HACS:** Open this repository, enable prereleases and use
  **Redownload** to choose the beta. Labels vary with the HACS version.

Restart Home Assistant afterwards; keep the existing integration and entities.
Compare readings with the app using the [device test guide](docs/testing-0.5.0.de.md).
Report the beta/HA version, device model and observed problem in an issue,
without credentials, tokens, serial numbers or private screenshots. Battery
command tests are optional and require enabling battery controls.

To leave beta testing, disable prereleases. For an immediate rollback, restore
your pre-beta backup; see the [Marketplace version guidance](https://www.home-assistant.io/integrations/marketplace/#installing-another-version).
Automations are not automatically adapted when sensor states change.

## Troubleshooting

Check the installed integration version, HA version and device/firmware model.
For login or connection failures, open **Settings → System → Logs →
Home Assistant Core** and look for `hoymiles_home.cloud_logging`.
Diagnostics identify `stage`, `reason` and, where relevant, numeric status codes.
Use debug logging for individual Live request details.
See [release and troubleshooting notes](docs/release-0.6.2.md).
A missing live-server address and a failed login can have different causes.
If readings stop, compare with the official app. Stale values in both may indicate
a shared device/cloud issue; this alone does not establish its cause.
A settings refresh may take several minutes after a transient startup failure.

Starting with v0.7.0b1, an explicit Home-only account response during Installer
or Enduser setup appears under **Settings → System → Repairs**. If the plant
opens in S-Miles Home, use **Reconfigure** on the existing entry and choose the
Home account type.

Installer and Enduser may also require a password or email step in the
official app. Complete that step there, then reload the integration entry.
If the email or password changed, save the updated sign-in details with
**Reconfigure** first.

For login reports, name the exact app tested: **S-Miles Home**, **S-Miles
Installer** or **S-Miles Enduser**, and the selected account profile. A website
login alone does not establish access through the Home API. Incomplete cloud
fields can leave individual entities unavailable without a request error.
Include the affected entity names and privacy-checked diagnostics when reporting
that case; missing measurements and unsupported features must not be guessed.
See [the Home sign-in change and troubleshooting notes](docs/release-0.6.2b2.md).

Download diagnostics for the affected integration under **Devices & services**.
Report the version, affected setting and matching app observation in an
[issue](https://github.com/Phil-0805/hoymiles-home-assistant/issues).
Do not publish credentials, tokens, serial numbers or unredacted screenshots.

## Manual installation

If the release includes **hoymiles_home.zip**, extract its contents directly into
`<config>/custom_components/hoymiles_home/`; `manifest.json` must be directly in
that folder. For a GitHub **Source code (zip)** archive or older releases,
copy its `custom_components/hoymiles_home` folder into `<config>/custom_components/`.
Restart Home Assistant and add the integration under **Devices & services**.

## Removing the integration

Starting with v0.7.0b1, you can delete a retired inverter from its Home Assistant
device page after removing it from the Hoymiles plant and waiting for discovery
to confirm the change. Home Assistant accepts the deletion when the loaded and
fresh device trees omit the selected inverter. For Home, they must agree on
any storage and share another inverter or a confirmed gateway after the last
inverter leaves. For Installer, both trees must be PV-only.
This only removes the Home Assistant device and its entities.

Open **Settings → Devices & services → Hoymiles S-Miles Home** and delete the
plant entry from its three-dot menu. Home Assistant removes the entry's devices
and entities. Repeat for every plant before uninstalling the integration files.
Review dashboard, automation and Recorder references to the removed entities.

- In the **Marketplace**, open the repository page and choose **Uninstall**. To remove
  any remaining plant entries and the files together, choose **Delete and uninstall**
  when offered. [Home Assistant instructions](https://www.home-assistant.io/integrations/marketplace/#uninstalling-a-repository)
- In **HACS**, open the repository, remove the download and restart Home Assistant.
- For a **manual installation**, remove `<config>/custom_components/hoymiles_home/`
  and restart Home Assistant.

There is no required cleanup in the Hoymiles app. Device settings previously
changed through Home Assistant stay in effect.

## Finding your station ID

Setup requires the numeric **station ID** (`sid`) of your plant, not the
inverter serial number or an individual device's numeric `id`.

1. Sign in to [S-Miles Cloud](https://global.hoymiles.com) in a desktop browser.
2. Open **Plant** (**Anlage** in German) and select your installation.
3. On the plant detail page, check the address bar. The maintainer has confirmed
   that the station ID can be obtained from the selected plant's URL:
   `https://global.hoymiles.com/website/plant/detail/<station-id>`.
   Copy the numeric station ID into the Home Assistant setup form.
4. For orientation, the portal also displays an ID directly below the plant
   name in the top-left corner. The maintainer's German interface labels it
   **Mikro-Energiespeicher ID**. A user in [issue #2](https://github.com/Phil-0805/hoymiles-home-assistant/issues/2)
   reports **PV microinverter ID** instead. Do not assume that every field
   with either label is the API station ID; use the confirmed URL value.

If you already use the Node-RED `hoymiles-watch` node successfully for this
plant, its configured `sid` is the station ID. Node-RED is not required.

Home/Installer setup checks device-tree access for the entered ID. Enduser
station monitoring instead validates authenticated metadata for that exact
station and a supported station type. After setup, check that the devices and measurements match
your plant. If the URL differs or you cannot identify a numeric station ID, ask
in issue #2 rather than entering a serial number. Never post passwords, login
tokens or unredacted diagnostics in a public issue.

## Privacy

Login data is sent to Hoymiles over HTTPS. The password is stored in Home
Assistant's local config entry for reconnects; protect the host and backups.
Account tokens are restricted to HTTPS Hoymiles hosts. Login permits one redirect
to the same auth path on explicitly allowed HTTPS API hosts, without forwarding
a previous token. Other API redirects remain blocked.
The integration sends no measurements or credentials to this project or an
additional analytics service. New cloud diagnostic logs use fixed labels and
structural information, without raw responses, identifiers or credentials.

The cloud API is undocumented and can change. This project is not independently
audited.

[MIT license](LICENSE) · [Release notes](https://github.com/Phil-0805/hoymiles-home-assistant/releases) ·
[Device test plan](docs/testing-0.5.0.de.md) · [Architecture and decisions](docs/architecture.md) · [Quality Scale audit](docs/quality-scale.md)

## Optional history sampling

Optional history sampling for fast-changing sensors is tracked in
[issue #51](https://github.com/Phil-0805/hoymiles-home-assistant/issues/51).
History sensors publish samples at the selected interval. Live sensors
continue updating as readings arrive. To reduce database writes, exclude the
corresponding live sensors from Recorder and use the history sensors for
charts. See the [Recorder setup guide](docs/history-sampling-usage.md).

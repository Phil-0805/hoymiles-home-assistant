# Battery heating, light and display (v0.5.2b2 beta)

These controls are included in v0.5.2b2. Tests use synthetic responses; actual device confirmation
is still needed before claiming support for a particular firmware/model.

Enable **Allow device controls (heating, light and display; beta)** in the
integration options. This permission is separate from battery mode/SOC controls,
defaults to off and adds no requests while off. Enabling it creates:

| Entity | Meaning / range |
| --- | --- |
| Allow battery heating | Permission for automatic battery heating, not forced heating or activity |
| Battery indicator strip | On/off, RGB colour and brightness (0–255) |
| Display brightness | Whole percent, converted to the cloud's 0–255 scale |
| Indicator strip off delay | 0–3600 seconds |
| Display off delay | 0–3600 seconds |
| Refresh device settings | Read settings; at least 30 seconds between manual refreshes |

Settings are read every 30 minutes using the existing shared account request
budget. Failed or unsupported settings do not prevent ordinary telemetry from
working. Settings older than 60 minutes become unavailable. Light/display
controls require exactly one explicitly identified AC battery controller in
the station's device tree. The controller must appear on a device topology path
with a valid address and consistent station identity.
The manufacturer web UI suppresses strip settings for serial prefixes 2805 and
2806; this integration follows that restriction while retaining display support.
Missing strip fields also disable strip controls.

Each change takes a fresh snapshot under a lock, preserves other returned
light/display fields, sends one write and verifies the entire result by readback.
The transport checks permission and target again after acquiring the account
budget. Readback is bound to the same target.
No optimistic state or automatic repeat write is used. Readback can be attempted
up to three times, three seconds apart. Avoid simultaneous app changes. A failed
confirmation can mean that the cloud did not confirm a write that already
reached the device; inspect the app before trying again. RGB changes without an
explicit brightness preserve the fresh brightness; turning on from zero uses
full brightness. Raw snapshots and controller addresses are not entity attributes.

The mobile app's named effects (Hoymiles, Rainbow, Aurora, etc.) and battery-level
lighting modes have no verified mapping in the inspected web client. They are
not exposed or assigned guessed command values. Zero-second delay is sent as
zero; no undocumented meaning such as “always on” is assumed.

## Manufacturer evidence

The public manufacturer web client was inspected on 2026-11-05:

- [Settings drawers](https://static.hoymiles.com/cdncache/website/js/index-COaHho1l.js):
  action 1518 for heating permission; action 1529 for RGB (`r/g/b`), strip
  brightness (`slb`), strip delay (`slot`), display brightness (`ldb`) and display
  delay (`sot`). SHA-256: `d932523a3183d7d24ad0ea26ae544eeaf63075b50189f3b5368974a9d0efd8f4`.
- [Command polling](https://static.hoymiles.com/cdncache/website/js/CommandState-BoPSD_r0.js):
  asynchronous read/write jobs and completion status.
  SHA-256: `5f65f776f7b0c49e92e60c0eb893e4992019cae0cef1ae7ea003265b354e0a57`.
- [Device transport](https://static.hoymiles.com/cdncache/website/js/device-AUWAMR52.js):
  `/pvm-ctl/api/0/dev/setting/read`, `/write` and `/status`.
  SHA-256: `57f331c97040a6976c0934c81652d4907e5cd5de9fe384207e3951fac3ed9596`.

Heating uses the manufacturer's `data.sid` station envelope. Light/display reads
use top-level `sid`, `dev_sn` and `dtu_sn`; writes put `sid` inside the complete
settings data. Existing station action-83 battery mode/SOC transport is unchanged.

## Live battery heating activity in v0.6.2b13

The S-Miles Home Android station overview shows its heating icon and status
message when the live response has top-level `bhs = 1` and `con = 1`.
`MainHomeSystemChildBmsV8Fragment.W0` resolves the selected station's live
URI using `/pvmc/api/0/station/get_sd_uri_c`. Its `V0` method posts
`{sid, m: 0}` to that URI, and `s0` reads the fields from the response data
and updates the heating icon and description. Home Assistant already uses
this live request for the Home profile.

The station binary sensor interprets an explicit 1 as active and 0 as
inactive, including short decimal strings. The sensor is created when a
valid connected reading first arrives. Missing or unsupported values and
offline samples make an existing sensor unavailable. It reports station-level
activity, uses the regular live refresh, and is independent of action 1518
and the heating permission switch. The Home profile is the verified app path
for this packet. A simultaneous Home Assistant and app comparison on the
HB4020X is pending. [Discussion #74](https://github.com/Phil-0805/hoymiles-home-assistant/discussions/74#discussioncomment-20415616)

Static inspection on 2026-12-15 used the manufacturer's public web entry and
its loaded `index-CBug6MYj.js` (SHA-256
`d96e4253c806956399a4055baf0858d09acfe1806ccc5fbac88a8732d2458438`) and
`index-CqGXhLb8.js` plant overview (SHA-256
`5988dc9a4cb04cdcdb7169b9365f4445bbe6b8c460f03ecf478302ef8caf3693`).
The heating status mapping comes from Android. [Hoymiles web client](https://global.hoymiles.com/website/)

The archived Android app from the APKPure mirror was `com.hm.balcony`
V3.0.1 (2026120400), confirmed from the XAPK and base APK manifests. The
mirror's signing identity was not independently verified. The app was inspected
without installation or execution. The XAPK SHA-256 was
`c143bbbe1b801bc7f5faee3793b0ed957b58c9ff5203c8ee3c20dd0bc66c3c5f`
and the base APK SHA-256 was
`6724ffd097494bbef8e38b9dfaa7578e1dfac48bfbcd5a94e56e69dae76c0a2d`.
[APKPure mirror](https://apkpure.net/s-miles-balcony/com.hm.balcony/download)

## Beta device check

After installing v0.5.2b2 and restarting Home Assistant, enable the new
option and compare the controls with the app. Change one setting at a time,
confirm it in the app, refresh HA, and restore the previous value. Check both
light and display delays in seconds. Heating may stay physically inactive after
permission is enabled because the device decides when warming is needed.
Record beta/HA version, model, firmware and observed behaviour when reporting
results; omit credentials, controller addresses and unredacted screenshots.

## Development for b4: unavailable settings

Heating/display and cutoff reads now report separate fixed failure categories
in diagnostics, with only known response field types. Raw cloud responses,
arbitrary error messages, tokens and device addresses are not included.
The existing mode/reserve "Battery settings access" status does not describe
these separate reads. A failed read does not stop ordinary telemetry.

Short decimal integer strings returned by the cloud are accepted consistently
with the Android app. Booleans, fractions and arbitrary strings remain invalid.
Lighting data encoded as JSON text is decoded within the existing size/depth
limits. Known numeric lighting fields are normalized for full readback;
unknown settings retain their original values and types.

These changes improve protocol compatibility and diagnosis. The b3 export from
a second station showed only "unavailable", so it did not establish a specific
cause. If settings remain unavailable, use the relevant refresh button after
the 30-second cooldown and provide a new diagnostic export rather than deleting
and recreating the integration. No device write is needed to test the read.

## B7: Never off delay

The Android V2.13.0 `LedTimeType` enum defines `NONE = 65535`, alongside 60,
300, 900 and 3600 seconds. `LedManagerPageActivity` uses this enum for both `slot`
(strip timeout) and `sot` (display timeout), for reading and writing.

The earlier parser rejected anything above 3600 for either field and consequently
rejected the complete light/display snapshot. An app screenshot from the second
installation shows Never for the strip, consistent with that failure. The exact
live response value has not been exported; the sentinel is independently
established by the inspected app implementation.

B7 accepts exactly the 65535 sentinel for these two fields
and preserves it through unrelated writes. It does not accept intermediate
out-of-range durations or use the sentinel for colour/brightness values.
Two new translated timeout selectors offer 1/5/15 minutes, 1 hour and Never.
Existing seconds numbers keep their entity IDs for automations and are
unavailable while Never is selected; they do not show 65535 as elapsed seconds.
Select a regular duration to restore the corresponding seconds number. Durations
set through the existing numeric control remain supported and are labelled
Custom in the selector when they differ from app presets.

Writes still require device-control permission, a fresh full snapshot, unchanged
counterparts and full readback. Confirmation on the originally affected device
remains pending.

## Local preparation for the v0.6.0 prerelease

Successful settings reads keep the 30-minute cadence. Generic failed reads may
be retried twice, after 1 and 3 minutes, without re-reading successful features
or repeating writes. Authentication/rate failures and invalid settings do not
get accelerated retries. Account pacing, status-poll bounds and server pauses
remain in force. See [timing and APK evidence](api-request-timing.md).

At the maintainer's request, the diagnostic sensor **Maximum power setting
(raw)** / **Maximale Leistungseinstellung (Rohwert)** (`battery_max_power`) is
retired. Only that config entry's exact sensor unique ID is removed from the
entity registry, including disabled/custom-named entries. The output-power
number, station device, other sensors and other entries are preserved. The old
unverified mode-setting raw field is not treated as equivalent to the separate
action-84/1532 output control; no values or automation calls are redirected.
Dashboards or automations explicitly referencing the retired sensor need manual
adjustment. This local change is planned for v0.6.0b1 instead of the previously
discussed b10; the prerelease has not yet been published.

## v0.6.2b7: separate AC battery sleep/wake permission

[Sleep/wake buttons](battery-sleep-wake.md) have their own permission, disabled
by default. Existing heating/display or battery-control opt-ins do not authorize
these commands. There is no new periodic read or inferred sleep-state sensor.
The app warns that sleep stops energy input/output, including off-grid supply.
Included in v0.6.2b7; device confirmation remains pending.

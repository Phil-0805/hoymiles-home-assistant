# AC battery sleep and wake — v0.6.2b7 beta

Implements [issue #65](https://github.com/Phil-0805/hoymiles-home-assistant/issues/65).
The reporter identifies a HiBattery 4020-X with a 4020-S extension and firmware
V01.03.02. Their app screenshot shows separate **Wake up** and **Sleep** actions.
This establishes the requested UI, not successful HA control or measured energy
savings. No authenticated account request or device command was made during
this work. Publication as v0.6.2b7 has been authorized; device confirmation remains pending.

## Controls and limits

The new **Allow AC battery wake and sleep commands (beta)** option is independent
of the existing battery and heating/display permissions, and defaults to off,
including upgrades. It creates two configuration buttons, **Wake battery** and
**Put battery to sleep**, for Home profiles only. Installer/Enduser stay read only.
One explicitly addressed type-12 AC battery controller is required. A type-10
extension is not a second command target; multiple, duplicate, malformed or
reserved controller identities are rejected rather than selected arbitrarily.

The official app warns that sleep stops energy input and output while app
control remains possible. This can interrupt off-grid supply. There is no
verified continuously readable sleep flag in this call chain, so the integration
exposes buttons, not a stateful switch, and does not claim physical sleep or zero
battery discharge based on a completed cloud job. Wake remains available with a
valid controller even when live measurements are unavailable. It does not require
the controller to publish live measurements before it can be woken.

No periodic requests are added, including when this option is enabled. Each
explicit press serializes behind a lock, takes a fresh authenticated device-tree
read for the configured station and confirms the same unique controller before
sending. Local station/tree identity, permission and unload state are rechecked
after awaits and immediately after the account request-budget wait, before each
HTTP request. Unload cancels active/queued commands. A command is submitted once,
then its job status is read at most ten times at the existing one-second poll
interval and account pacing, within a 90-second operation timeout. HTTPS checks,
redirect rejection, account limits and server pauses remain in force.

These are one-shot commands without a settings snapshot or counterpart to
preserve. The fresh read validates device identity; it is not a fabricated read
of a sleep setting. The complete relevant confirmation is the returned job code.
Missing/invalid IDs, failed/stopped/timed-out commands, invalid status, auth/rate
or transport failures do not trigger resubmission. A confirmation error can occur
after the command has reached the device: check the app before another press.
No optimistic persistent sleep state, retries of writes, automatic overnight
schedule, telemetry inference or changes to output-power settings are added.
Cloud log stages are fixed `battery_sleep_command` / `station_command_status`;
serials, job IDs, raw responses and server messages are not exported.

## Public web evidence, inspected 2026-11-29

Started at the actually loaded
[manufacturer entry](https://global.hoymiles.com/website/), then followed its
current imports. Assets are under `https://static.hoymiles.com/cdncache/website/js/`.
The route `/plant/detail/:id/devices` imports `index-BeZCsgIU.js`, which imports
`index-CIxiS28J.js`. Its operation dispatcher maps `inverterBootAurora` to 85 and
`inverterShutDownAurora` to 86, with the manual-sleep warning. The similarly named
`manualSleepMode` operation maps to **1026 for a different inverter operation**;
it must not be substituted for the AC battery action.

The shared command drawer imports `CommandState-B5dszcdE.js`. Its default command
branch sends `sendDeviceCommand`, with code 2 executing / 0 success. The entry's
request wrapper resolves the web command transport to
`/pvm-ctl/api/0/dev/command/put` and `/put_status`. This web envelope/transport is
not used for the mobile implementation below.

| Artifact | SHA-256 |
| --- | --- |
| Entry HTML | `6405b2e2f8ef2ad108c6edd8b25319b9d7ed3c1ed956337dade4d318414c3b05` |
| `index-Bjf1_zz4.js` | `fd2c514b916878c252cecbe88c70caea705df649ad1b9c864f50b706ea04d6c4` |
| `index-BeZCsgIU.js` | `80310608952d1d2f8108d4babbdbf6a9cd5b97890b0c45ae0b4aa1c6cf9121b0` |
| `index-CIxiS28J.js` | `58a04d63fcb887366e48f43bdcff61e0555534256a853a783258ec87fb111b6a` |
| `CommandState-B5dszcdE.js` | `c7ceb6489584a2490c493877621b4e27d645c9284effe09082310f7234e82067` |
| `device-DTNrVYal.js` | `a8a09969a3e7cb5fc1394fbb5edf293d9c1a506c65cb5450d107bfc771360d89` |

## Static Android evidence, inspected 2026-11-29

Downloaded the existing documented
[APKPure mirror](https://apkpure.net/s-miles-balcony/com.hm.balcony/download)
using its `https://d.apkpure.net/b/XAPK/com.hm.balcony?version=latest` link.
The actual XAPK manifest and decoded base AndroidManifest.xml identify `com.hm.balcony`, **V2.14.0**, version
code **2026110903**. This is a third-party mirror; publisher-signature authenticity
has not been independently confirmed. Hashes match the previously inspected
2026-11-18 archive:

- XAPK: `939c6ba7f56a494ef4bb39453616a57ac3a09b828274f0638ace5a2e0f4d5392`.
- Base APK: `d3f39915b8164045ae4a7107aed3232f6fe8fe201c9f1d7543e5919b26127650`.

The APK was not installed or executed. ZIP/assets and resource XML were inspected,
then JADX 1.5.6 single-class outputs were used. `BMSBleCloudMoreSettingActivity`,
its view binding and `HttpHelper` decompiled without reported errors. The parent
`BMSBleCloudSettingActivity` had six errors; its reconstructed methods are not
used to establish the command values or payload.

Verified chain:

1. `activity_bms_ble_cloud_more_setting.xml`: `tvTurnOn` has `jg_528` (wake),
   `tvTurnOff` has `jg_530` (sleep). `jg_529` asks to wake and resume work;
   `jg_531` warns about stopping energy input/output.
2. `ActivityBmsBleCloudMoreSettingBinding.bind` maps `f15970c` to `tvTurnOff`,
   `f15971f` to `tvTurnOn`.
3. `BMSBleCloudMoreSettingActivity.m0` binds the wake confirmation to `g0`, which
   calls `j0(85, true)`; sleep binds to `X`, calling `j0(86, true)`.
4. `j0` selects `PVMC_STATION_CTL_PUT_C` for `true`, obtains the selected
   controller SN from `StationDeviceInfoUtil.h()` and calls
   `HttpHelper.A(sn, sn, action, null)`. `A` includes `dev_sn`, `dtu_sn`, `action`
   and adds `data` **only if non-null**. Thus no `sid`, no `data`, no type and no
   extension address is included. This differs from action-1537 addressing.
5. `k0(job, true)` selects `PVMC_STATION_CTL_PUT_STATUS_C`, with `HttpHelper.C`
   producing `{id: job}`. Its callback parses `code` via `ECommandStatus`, reports
   completion/failure and polls executing after 1000 ms. It does not read a
   separate sleep setting or resend the PUT on an executing status.
6. `assets/domain/online_domain.json` maps these keys (did 0, existing data host)
   to `/pvmc/api/0/station_ctl/put_c` and `/pvmc/api/0/station_ctl/put_status_c`.
   The integration uses these mobile paths, not `write_c`/`setting_status_c`.

Foreign source files and the screenshot remain outside the repository. Only this
protocol summary and synthetic tests are tracked. Automated tests establish the
transport and safeguards; app comparison and physical behavior on the reporter's
setup remain to be confirmed in a beta.

## Follow-up after v0.6.2b7

[The reporter](https://github.com/Phil-0805/hoymiles-home-assistant/issues/65#issuecomment-7443071537)
sees both buttons but cannot press them. b7's target selection walks only
`children`. The [existing Android tree trace](b9-daylight-investigation.md#home-topology)
documents the Home `DevicesDTO.devices` branch used by `select_device_c`. A
synthetic Home tree with one controller under `devices` reproduces the disabled
buttons in b7. The follow-up walks both documented branches and still requires
exactly one valid controller across the entire tree. The 4020-S extension
remains ineligible, and repeated controller entries, differing station IDs
and malformed branches fail closed. Both the local and fresh preflight tree
checks use this selector.

The standard diagnostics now include `battery_sleep.status`, a fixed reason
such as `no_controller`, `multiple_controllers`, `invalid_controller_address`
or `ready`. The export contains neither the tree nor controller addresses.
Frank's exact tree layout and the effect on his installation remain unverified.

## Beta check

Enable the separate option and verify the two buttons appear for the main AC
battery. With an interruptible test load, press Sleep once and compare behavior
in the official app, then press Wake once and verify normal operation resumes.
Do not infer that the battery itself is powered off or that all standby loss
is eliminated. Record beta/HA version, model, firmware and observed behavior,
without device IDs, tokens or unredacted screenshots. On an unconfirmed command,
inspect the app before another attempt.

# v0.6.2b7 — AC battery wake and sleep buttons

Adds the separately enabled wake/sleep controls requested in
[issue #65](https://github.com/Phil-0805/hoymiles-home-assistant/issues/65).
The reporter uses a HiBattery 4020-X with a 4020-S extension, firmware V01.03.02.
Official Android and current public web sources establish the commands;
operation on the reporter's installation still needs beta testing.

## New controls

Under **Settings → Devices & services → Hoymiles S-Miles Home → Configure**,
enable **Allow AC battery wake and sleep commands (beta)**. It defaults to off,
including after upgrades, independently of existing battery and device controls.

- Adds **Wake battery** and **Put battery to sleep** configuration buttons.
- Requires exactly one valid AC battery controller in the station device tree.
  The extension battery is not separately selected or addressed. Invalid,
  duplicate or ambiguous controller identities prevent sending a command.
- Works with the **Home** account profile. Installer and Enduser remain read only.
- Wake remains usable when live measurements are unavailable, provided the
  controller is identified. Enabling the option adds no periodic requests.

**The official app warns that sleep stops energy input and output. This can
interrupt off-grid supply.** Use an interruptible test load and compare the
result in the official app. Do not assume sleep powers the battery completely
off or eliminates all standby consumption.

## Command verification and safeguards

The mobile app's action 85 wakes the controller; action 86 puts it to sleep.
The integration uses the evidenced mobile command transport and controller
addressing, distinct from existing settings writes.

Each explicit press takes a fresh authenticated device-tree read under a lock,
confirms the same unique controller and rechecks permission, station identity,
local topology and unload state before sending, including after account-budget
waits. Commands are serialized and unload cancels active/queued work.

One command is sent, followed by at most ten status reads at the existing
one-second poll interval, within a 90-second operation timeout. Existing shared
account pacing, HTTPS verification, redirect rejection and server pauses apply.
A completed cloud job is the confirmation; no continuously measured sleep state
is established, so these are buttons rather than a stateful switch.

There are **no automatic command resubmissions**. If confirmation fails or times
out, inspect the app before pressing again: a command may have reached the
controller despite missing confirmation. No schedules, telemetry-derived sleep
state, output-power changes or changes to energy integration are included.

## Beta test

1. Enable beta versions in HACS, update to **v0.6.2b7** and restart Home Assistant
   Core. Keep the existing integration entry.
2. Enable the separate wake/sleep option and find the two buttons on the station.
3. With a safe-to-interrupt test load, press **Put battery to sleep** once and
   compare the official app and actual power behavior.
4. Press **Wake battery** once and check that normal operation resumes. Also
   check wake with unavailable live measurements if that situation occurs.
5. Report beta/HA version, model, firmware and observed behavior. If buttons
   stay unavailable or a command is unconfirmed, include the standard integration
   diagnostics and fixed warning stages, with identifiers and credentials removed.

## Validation and remaining investigation

Local validation: **1,503 HA tests** on HA 2026.10.4 and 2026.11.0, **56 unit
 tests**, Python syntax, translation-key parity and whitespace checks. The 74 new
synthetic cases cover exact command transport, malformed IDs/status, poll caps,
fresh target checks, multiple controllers, permission/context changes, account
waits, serialization, unload and read-only profile isolation. Release CI checks
both HA versions, HACS and Hassfest before publication.

[Issue #67](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67) was also
reviewed: sensor names and counter bindings are consistent. The affected hybrid
installation's account profile and charging-direction evidence are still needed;
this beta does not swap labels, signs, counters or historical statistics.
See the [investigation](https://github.com/Phil-0805/hoymiles-home-assistant/blob/v0.6.2b7/docs/issue-67-battery-energy.md).

No real Hoymiles accounts or device commands were used during implementation or
tests. Static source provenance, hashes and limits are recorded in the
[sleep/wake protocol notes](https://github.com/Phil-0805/hoymiles-home-assistant/blob/v0.6.2b7/docs/battery-sleep-wake.md).
Earlier b6 fixes remain included; this release makes no new claim that #61 is
resolved on every installation.

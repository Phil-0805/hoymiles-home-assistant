# v0.6.2

This release brings the v0.6.2 beta changes to the stable channel. If you're
updating from v0.6.1, keep your existing integration entries and restart Home
Assistant after updating through HACS.

The station settings dialog has shorter help text and puts the key details
next to each option.

## Home monitoring and controls

- **Battery heating active** displays the heating state reported by supported
  stations. The **Allow battery heating** switch still controls permission for
  automatic heating.
- **Wake battery** and **Put battery to sleep** are separate opt-in buttons for
  a single verified AC battery controller. These controls remain in beta.
  Home Assistant confirms the cloud command status. Sleep can interrupt energy
  input, output and off-grid supply.
  [Command behavior and device requirements](https://github.com/Phil-0805/hoymiles-home-assistant/blob/main/docs/battery-sleep-wake.md)
- **Six PV inputs** are supported on explicitly identified HMT-1800-6T and
  HMT-2250-6T models. PV5 and PV6 get power, voltage and current from module
  charts. Existing PV1–PV4 entity IDs are preserved.
- **Output power** continues to use the cloud's reported settings and limits.
  Supported HiFlow HF-800-WB stations with the percentage mode get a separate
  **2–100%** control. On a confirmed single-inverter PV station with no battery,
  the setting can be shown as read-only when the control target is unresolved.
  Editing requires a verified target, fresh settings and readback.
- Home sign-in again starts directly with pre-inspection. A validated station
  can finish setup while Live is unavailable, and missing inverter metadata
  gets bounded retries. Confirmed PV-only stations can skip battery reads.

## Enduser and energy

- **Grid import while the battery charges** displays the expected signs in
  Standard mode when the reported measurements confirm that power balance.
  The reporter confirmed the corrected grid sign on a HiOne-16T-G4.
  [Issue #90](https://github.com/Phil-0805/hoymiles-home-assistant/issues/90)
- **Power direction correction** is per plant. Use **Standard** by default,
  and choose a reversal only after comparing the readings with the official
  app. Changing the battery direction option during the day pauses the battery
  energy counters until the next midnight in the station's timezone.
- At **0 W grid power**, the integration can derive battery direction when
  the reported PV, house load and battery power agree. This covers solar
  charging and discharge to the house, including when PV power is 0 W.
- During a scheduled Live wait, the latest confirmed Enduser readings can
  stay visible for up to five minutes from the original sample, with a
  `last_confirmed_at` timestamp. Station totals continue to refresh. Gaps without
  measurements do not contribute to locally calculated energy.
- Enduser reconnection uses station access metadata. Setup also checks for
  duplicate verified plant entries across account profiles.

## Optional history sampling

Select **10, 15, 30 or 60 seconds** to create separate history entities for
supported power values and daily energy counters. The option defaults to off.
The originals keep their entity IDs and Live behavior. Recorder writes only
decrease if you exclude the corresponding originals from Recorder.
[Setup and Recorder examples](https://github.com/Phil-0805/hoymiles-home-assistant/blob/main/docs/history-sampling-usage.md)

## Compatibility and known limitations

- Installer and Enduser remain experimental, read-only profiles. The recent
  Enduser dropouts reported in #47 still need the exact affected version and
  an outage diagnostic. [Issue #47](https://github.com/Phil-0805/hoymiles-home-assistant/issues/47)
- The new read-only path for an unresolved standalone inverter is covered by
  synthetic tests. A retest on the originally reported installation is still
  pending. The separate HiFlow percentage control also awaits a field report.
  [Issue #61](https://github.com/Phil-0805/hoymiles-home-assistant/issues/61) · [Issue #86](https://github.com/Phil-0805/hoymiles-home-assistant/issues/86)
- Chart sensors keep their source timestamps and become unavailable when the
  cloud stops supplying usable data. Cloud settings and measurements depend
  on the station, account and firmware.

Thanks to @Max7730, @flo1990m, @Jordan87, @bigrup, @pschaich69 and @acca84
for testing, reporting regressions and sharing comparisons with the Hoymiles app.

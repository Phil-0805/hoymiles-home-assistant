# v0.6.2b11

This prerelease includes the changes from [v0.6.2b10](release-0.6.2b10.md).
The latest stable release remains v0.6.1.

## Correct reversed Enduser battery readings for one plant

Enduser plant options now include **Reverse battery charge/discharge direction**.
Enable it if the Hoymiles portal and Home Assistant show opposite directions
during both charging and discharging. The option defaults to off and applies to
the plant's new battery power readings, activity and daily energy accumulation.
Previously recorded energy stays as recorded. If the cloud omits usable battery
direction, live battery power and activity can still be unavailable, while the
daily totals stay visible and pause until usable readings return.

Thanks to @Jordan87 for comparing both directions and confirming that the daily
totals now stay visible. The new option is ready for testing on the affected
plant. [Issue #67](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67)

## Test on the affected plant

1. Select v0.6.2b11 in HACS and restart Home Assistant.
2. Go to **Settings → Devices & services → Hoymiles → Configure** and enable
   **Reverse battery charge/discharge direction** for the affected Enduser entry.
3. Compare Home Assistant and the Hoymiles portal during charging and
   discharging. Check that the matching power sensor and daily total update.
   For a full day of corrected totals, check again after local midnight.

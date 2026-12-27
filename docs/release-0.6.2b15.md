# v0.6.2b15

## Enduser battery discharge with zero-watt grid links

The solar discharge fallback now accepts valid flow links among solar, the
house, and the grid when measured grid power is explicitly 0 W. This covers
the reported sample with 31 W solar production, 2,086 W house load, and
2,055 W battery discharge, where both flow links pointed to the grid and
the cloud omitted the battery direction. The 10 W and 1% agreement checks
still apply, and a reported battery direction takes precedence.

After updating through HACS and restarting Home Assistant, keep your current
power direction setting. While solar and the battery are supplying the house
at 0 W grid power, compare **Battery power** with the S-Miles Home app and
check that **Battery energy discharged today** increases.
Thanks to @bigrup for capturing the flow links and matching measurements.
[Issue #79](https://github.com/Phil-0805/hoymiles-home-assistant/issues/79) ·
[Related issue #67](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67)

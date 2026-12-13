# v0.6.2b12

## Restore Enduser battery readings during house-only discharge

Home Assistant can now show battery discharge power and count it towards the
daily discharge total when Hoymiles sends an empty flow list and the same live
sample reports 0 W from both PV and grid, with battery power matching the
positive house load exactly. If charger power is reported, it must also be 0 W.
Samples with insufficient data still show unavailable battery power and pause
the daily counter until usable readings return.

Thanks to @Jordan87 for the portal screenshots and the diagnostics captured
while the battery was supplying the house. [Issue #67](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67)

To test, select v0.6.2b12 in HACS and restart Home Assistant. During house-only
discharge with no solar generation or grid exchange, compare **Battery discharge
power** with the portal and check whether **Battery energy discharged today**
starts increasing.

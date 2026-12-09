# v0.6.2b10

This prerelease includes the changes from [v0.6.2b9](release-0.6.2b9.md).
The latest stable release remains v0.6.1.

## Enduser battery totals stay visible during gaps in direction data

If the station is still connected and battery direction temporarily disappears,
the daily charge and discharge sensors retain their recorded values for the
station's local day. A restart can restore totals already established that day.
Accumulation resumes after consecutive valid battery samples. Instantaneous
battery sensors are unavailable while their direction is unknown.

The charging comparison in issue #67 confirms a direction mismatch on the
reported HIT system. A simultaneous reading during confirmed discharge is
still needed to establish the mapping. [Issue #67](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67)

## Live data logging

When station totals can still refresh, the integration logs the loss of live
measurements once at Info and logs their return once when a connected sample
arrives. Home Assistant's coordinator handles failed full refreshes. Details
about individual live requests and internal retries are available in debug
logs. [Home Assistant Quality Scale](https://developers.home-assistant.io/docs/core/integration-quality-scale/rules/log-when-unavailable/)

## Test on the affected station

1. Select v0.6.2b10 in HACS and restart Home Assistant.
2. With the station connected and the battery totals already populated, check
   whether the totals stay visible when the instantaneous battery data becomes
   unavailable after charging stops.
3. During confirmed discharge, compare the battery direction and power in
   Home Assistant and the Hoymiles portal at the same time. Attach a fresh
   integration diagnostics export to issue #67.

# v0.6.2b13

## Enduser grid and battery power direction

An Enduser plant can now reverse both grid and battery power signs in
**Settings → Devices & services → Hoymiles S-Miles Home → Configure**.
Choose **Reverse grid and battery directions** under **Power direction
correction** for the setup in issue #76. Plants already using the
battery-only correction keep it when updating.

After updating in HACS and restarting Home Assistant, compare **Grid power**
with the external meter and check **Battery power** while the battery charges.
Grid import and battery charging should both be positive. During the next
charge, **Battery energy charged today** should increase. The correction
applies to new samples. Compare a full day of corrected battery totals after
the next midnight in the station's configured timezone. [Issue #76](https://github.com/Phil-0805/hoymiles-home-assistant/issues/76)

## Battery heating activity

S-Miles Home plants that report a valid heating state now get a
**Battery heating active** binary sensor. It uses the existing live telemetry
and is independent of the **Allow battery heating** switch. After updating,
compare the sensor with the app's heating icon when heating starts and stops.
The sensor appears after the first valid reading and becomes unavailable when
the station goes offline or the heating state cannot be read. Thanks to @acca84
for the screenshot from the HB4020X. [Discussion #74](https://github.com/Phil-0805/hoymiles-home-assistant/discussions/74#discussioncomment-20415616)

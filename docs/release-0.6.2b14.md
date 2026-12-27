# v0.6.2b14

## Enduser battery discharge while solar is generating

An Enduser battery can now report discharge while solar is generating even
when the cloud omits the battery flow direction. The integration uses the
reported battery magnitude when grid power is explicitly zero, there is no
reported EV charger load, and house load minus solar production agrees with
that magnitude within 10 W and 1%. A reported battery direction still takes
precedence.

After updating in HACS and restarting Home Assistant, keep your current power
direction correction. When solar and the battery are supplying the house
together with grid power at 0 W, compare **Battery power** with the S-Miles
Home app and check whether **Battery energy discharged today** increases.
Thanks to @bigrup for the measurements and testing.
[Issue #79](https://github.com/Phil-0805/hoymiles-home-assistant/issues/79) ·
[Related issue #67](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67)

## Battery heating labels

The battery heating sensor now shows **Heating** or **Inactive** in English
and **Heizt** or **Inaktiv** in German.

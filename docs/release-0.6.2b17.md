# v0.6.2b17

## Enduser battery discharge at 0 W solar and grid power

Battery power can now report discharge when solar and grid power both read
0 W and the reported battery power exactly matches the house load. A valid
flow list can contain links among solar, grid and the house even when the
battery link is absent. A reported battery direction still takes precedence.

A regression test combines the reported 579 W house load and battery reading
with synthetic flow links. It verifies −579 W Battery power and an increase
in Battery energy discharged today.

After updating through HACS and restarting Home Assistant, keep your current
power direction setting. When the battery alone supplies the house, compare
Battery power with S-Miles Home and check that Battery energy discharged today
increases.

Thanks to @pschaich69 for reporting the follow-up and sharing the app readings.
[Issue #79](https://github.com/Phil-0805/hoymiles-home-assistant/issues/79)

## Architecture documentation

The English and German READMEs now link to the architecture overview, C4
diagrams and architecture decision records.

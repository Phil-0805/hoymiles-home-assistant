# Issue #67: battery charge/discharge energy direction

Review date: 2026-11-29. [Report](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67):
integration 0.6.1, HIT-10L-G3S, Sluxer 30 kWh, firmware V01.05.02. The reporter
expects approximately 6 kWh charged from the grid. Their screenshot shows
37 Wh charged and 5975 Wh discharged. No account profile, diagnostics, current
power/status fields or same-time official-app comparison are supplied.

## Code findings

The names and storage bindings are not swapped:

- `sensor.py`: `battery_charge_energy_today` reads `battery_energy.charge_wh`;
  `battery_discharge_energy_today` reads `battery_energy.discharge_wh`.
  English/German translation keys have the corresponding names.
- `coordinator.py::_update_battery_energy` integrates live power, not a cloud
  daily-charge/discharge total. Only accepted consecutive samples no more than
  one minute apart contribute. Daily reset follows the configured station
  timezone. Restart restoration preserves each counter under its own key.
- `energy.py::split_battery_power` uses explicit Home `brs` 1=charging,
  2=discharging, 0=idle. This mapping has reported confirmation on WB/HiBattery
  setups, not independently on this HIT/Sluxer installation. With missing or
  unrecognized relay code the existing fallback uses positive battery power as
  charging, negative as discharging. A model's different signed-power convention
  could therefore affect both power sensors and integrated energy, not just names.
- Enduser ES data takes a different path: `enduser.py::parse_live` derives sign
  from explicit flow nodes, battery=2, `o`=source / `i`=destination, and does not
  synthesize a Home relay code. Battery inflow becomes positive charging power.
  Installer currently retains the existing generic live interpretation; it does
  not use the Enduser ES adapter. The reporter's selected profile is unknown.

A synthetic check exercised the current adapter -> coordinator integration ->
sensor-description value chain with sixty one-minute intervals at 6000 W.
Enduser grid-to-battery and Home charging relay each produced 6000 Wh **charged**
and 0 Wh discharged; the opposite directions produced 0 / 6000 Wh. No cloud
connection, physical device test or reproduction of the reporter's payload was
performed. This verifies known paths, not the affected hardware's direction.

## Current manufacturer cross-check

The fresh public [web entry](https://global.hoymiles.com/website/) and its
`index-Bjf1_zz4.js` route table, already recorded in
[sleep/wake provenance](battery-sleep-wake.md), import
`index-afhbkBkd.js` for `/plant/detail/:id`.
Downloaded from `https://static.hoymiles.com/cdncache/website/js/` on 2026-11-29;
SHA-256 `9d5eb48351437dff7b2aed952dd4f8ba793d47a9e46e894cb7b67580b7a24bf7`.

Its flow UI maps live `o/i` to source/destination edges, and battery display uses
`es.bp`. The energy Sankey labels `bms_in` as `plant.toBattery`, `bms_out` as
`plant.fromBattery`. This is consistent with the existing Enduser flow adapter
and the earlier Android trace in [Enduser protocol](enduser-app-protocol.md).
It does not establish which live schema or relay/sign convention this reporter's
account delivers. No account-specific URLs or commands were requested.

## Beta decision and missing evidence

No global label, sign, relay-code or historical-statistics swap is justified.
No runtime change for #67 has been made. Keep this investigation separate from
the sleep/wake implementation and from confirmed WB/HiBattery behavior.
A profile/model-specific correction needs the affected account's evidence first:

1. Selected integration account profile: Home, Installer or Enduser.
2. Fresh integration diagnostics during a clearly identified charging interval,
   plus the simultaneous HA **battery power**, **charge power** and **discharge
   power** readings. Use the official diagnostics export; do not request a raw
   authenticated capture, credentials, token or signed live URL.
3. The same-time official app's charging/discharging indication and power, and
   whether HA was running throughout the reported charging period. Confirm the
   station timezone and when these locally integrated counters started/reset.

Do not infer an actual 6 kWh measurement from the screenshot or silently rewrite
existing Recorder/energy statistics. If evidence establishes a direction mismatch,
fix the relevant adapter and regression-test both power and energy, missing and
ambiguous direction, continuity/freshness and preservation of other profiles.
No issue comment was posted or issue closed during this review.

## Follow-up after the reporter's screenshots

[Jordan87 confirmed the Enduser profile](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67#issuecomment-7272951239).
From about 15:00 to 16:00 the station reports Connected and SOC rises from 20%
to roughly 38%. HA's discharge-power sensor shows about 6 kW through this
period and the discharge counter rises accordingly. The mismatch is already
present in the power sensor before integration into daily energy. A separate
screenshot shows battery power, activity and both energy counters unavailable
while the station remains connected and still reports SOC, PV and load.
These screenshots do not show the source flow data or the official app's
simultaneous direction.

The standard diagnostic export now includes `battery.enduser_direction`.
For a connected Enduser ES sample it reports the battery edge classification
(`in`, `out`, `missing`, `no_edge`, `bidirectional`, `invalid` or
`unknown_node`) and the sign of `es.bp` before direction normalization.
The existing `battery.power` still reports normalized power. Together, these
fields distinguish a sample where the adapter sees an outbound edge during
charging from a sample whose nonzero power cannot be classified. They contain
no raw edges, numeric node IDs or payload values. Direction normalization,
energy integration and Recorder history keep their existing behavior pending
a simultaneous app comparison and diagnostics from the affected setup.

## b9 diagnostics and b10 daily totals correction

In the [charging comparison](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67#issuecomment-7565440853),
the Hoymiles portal shows Force Charge Mode, 999 W and 28% SOC. The b9 export
has the Enduser ES schema, the same power magnitude and SOC, a positive raw
battery power sign, and an outbound edge according to the adapter. The
normalized value is −999 W. The HA chart also shows negative grid power during
portal-reported grid import. The available evidence confirms the direction
mismatch during charging on this installation. A sample during confirmed
discharge is still needed to establish the mapping in both directions.

The [export after charging stopped](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67#issuecomment-7565500697)
still has live station data and SOC. The raw battery power is positive and the
adapter finds no battery edge. The instantaneous battery sensors lack a
direction and become unavailable.

b10 keeps the already calculated Enduser battery totals visible
during this gap while the station remains connected and the totals belong to its
current local day. The first valid battery power sample establishes that day's
counters. A saved same-day observation marker supports restart during a gap.
An older saved total is retained internally and becomes visible on the next
valid battery sample. The integration stops accumulating through the gap and
waits for two consecutive valid samples before adding energy again.

## Confirmed discharge and station-specific correction

The [discharge comparison](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67#issuecomment-7595524337)
shows 999 W leaving the battery in the Hoymiles portal, with 674 W supplying the
house and 325 W exported to the grid. The b10 Enduser ES export reports a
positive raw battery power sign again, but this time the edge is classified as
`in`. The adapter publishes +999 W and `charging`. Together with the charging
comparison, this confirms a reversed battery direction for the two observed
operating conditions on this station. The raw power sign was positive in both.

The Enduser option **Reverse battery charge/discharge direction** reverses the
interpreted battery edge for that config entry's ES station. It defaults to off.
Turn it on when the portal comparison shows a reversal in both directions. The
normal power sensors, activity and daily counters then use the corrected
direction for new samples. The option leaves grid interpretation and previous
energy readings intact. The daily totals start a fresh count at the next local
day boundary. Diagnostics keep the original edge classification and include
`flow_reversed` to show when the correction was applied.

The reporter confirms that the daily totals stay visible with b10. Whether
the house-only discharge period loses the battery edge still needs an export
from that period. Missing or ambiguous battery direction still leaves nonzero
instantaneous power unavailable and pauses accumulation.

## House-only discharge in b11

The [house-only comparison](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67#issuecomment-7627966248)
shows 735 W from the battery to the house with PV and grid at 0 W in the
portal. The b11 export shows available Enduser ES live data, 0 W PV, 34% SOC,
`flow=no_edge`, positive reported battery power, and the reverse option active.
It does not include raw grid, load or battery magnitudes, or whether the flow
list was empty. The raw sign was positive during both confirmed directions.

The local adapter derives discharge when the same connected sample has an empty
flow list, explicitly zero PV and grid, a positive house load exactly matching
the battery power magnitude, and zero charger power if the charger field is
present. Missing or contradictory PV, grid, load or battery values and any
reported edges leave this fallback inactive. The derived direction is already
canonical, so it is independent of the reverse option. Normal live sensors and
daily energy integration consume the resulting power. Diagnostics identify the
fallback with `inferred_from_house_load`. Confirmation on the reported station
requires a new sample after updating.

The public [Hoymiles web entry](https://global.hoymiles.com/website/) on
2026-12-13 loaded `index-DS2ocv-T.js` (SHA-256
`bf9eee833cb50a9c9e33ac567ab1008a10accf77ce531e22aea9d64dda2a43c2`). Its
plant-detail route loaded `index-DQTFoNFj.js` (SHA-256
`acc0c5b3750a36d3fb6d9032d971d8061bb0b600404c312a5fba026d5a5b7d57`).
`StorageFlow` displays `es.pp/gp/lp/bp/sp` as PV, grid, house load, battery and
charger respectively, and uses `flow` for its direction graphics, with a
separate EMS flow source. The portal screenshot and diagnostics do not establish
why the portal had a direction while the integration lacked one.

## Follow-up with PV generation

[#79](https://github.com/Phil-0805/hoymiles-home-assistant/issues/79) reports a
connected Enduser ES station with roughly 70 W PV, 2,075 W house load, explicit
0 W grid power, and a battery reading of roughly 2,005 W without a battery edge.
The b13 direction correction confirmed in
[#76](https://github.com/Phil-0805/hoymiles-home-assistant/issues/76) applies to
reported edges. This sample needs the adapter to derive the discharge direction.

b14 added a fallback for a connected sample with positive PV below house
load, explicit zero grid power, and zero EV charger power if that field is
present. It required an empty flow list or a single link between solar and
the house. The battery magnitude must agree with house load minus PV within both
10 W and 1% of the reported battery magnitude. This local tolerance allows small
discrepancies in the measured balance. The adapter publishes the reported
battery magnitude with a discharge sign and records
`inferred_from_pv_and_house_load` in diagnostics.

The [b14 follow-up from bigrup](https://github.com/Phil-0805/hoymiles-home-assistant/issues/79#issuecomment-7771299101)
shows two edges, PV to grid and house to grid, at a measured 0 W grid power.
With 31 W PV and 2,086 W house load, the 2,055 W battery magnitude matches
the balance exactly. The fallback now allows valid edges among PV, house
and grid in this zero-grid case. Any reported battery direction still takes
precedence. Missing or invalid flow lists, charger edges, and nonzero grid
power prevent the inference. The zero-PV exact-match rule still applies.
Confirmation of this follow-up on the reported station is pending.

A separate [b15 report in #79](https://github.com/Phil-0805/hoymiles-home-assistant/issues/79)
shows the solar charging case on a HiOne-16T-G3 with a HiBox-63T-G3 and the
standard direction setting. Battery power was unavailable in Home Assistant
while SOC remained available. The portal showed about 4,220 W PV, 3,840 W
house load, 0 W grid power and 383 W battery charging. The portal values are
rounded and the report does not include the matching live flow list.

The zero-grid PV fallback now also accepts a solar surplus when its magnitude
agrees with the battery reading within the existing tolerance. It publishes
the reported battery magnitude as positive charging power. The same flow
validation and reported-direction precedence apply. A synthetic regression
sample using the portal values verifies that the daily charged counter
increases. Confirmation on the reported station is pending.

## Follow-up with both PV and grid at zero

The [b16 follow-up in #79](https://github.com/Phil-0805/hoymiles-home-assistant/issues/79#issuecomment-7831578846)
shows 579 W of battery discharge and 579 W of house load with PV and grid
both at 0 W. The reporter still saw gaps in Home Assistant. The screenshot
shows the app readings. The corresponding cloud flow list is unknown.

The zero-PV fallback now accepts the same valid PV, house and grid edges
as the PV fallback when the list has no battery edge. It still requires
an exact match between the house load and reported battery magnitude. A
synthetic sample combines the reported readings with previously observed
grid edges and verifies −579 W and an increase in daily discharged energy.

# v0.6.2b23

- **Enduser grid import while the battery charges**
  ([#90](https://github.com/Phil-0805/hoymiles-home-assistant/issues/90)).
  In **Standard** mode, Home Assistant can correct both power signs when
  house load exceeds PV generation and the measurements only balance with
  grid import and battery charging. Manual direction settings take precedence.
  Diagnostics record when the power balance corrected the battery direction.

Update through HACS, restart Home Assistant, and keep **Power direction
correction** on **Standard**. Compare **Grid power** and **Battery power**
with the S-Miles Home app when PV is generating, the battery is charging,
and the house is importing from the grid. The reported screenshot values
are covered by a regression test. Confirmation on the affected installation
is pending.

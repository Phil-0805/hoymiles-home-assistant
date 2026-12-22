# v0.6.2b22

- **Standalone PV output limit** ([#61](https://github.com/Phil-0805/hoymiles-home-assistant/issues/61)).
  When S-Miles Home confirms that a station has no battery and its device tree
  contains exactly one inverter, Home Assistant can read the station's output
  limit even if the inverter model is unresolved. With output controls enabled,
  the confirmed value appears as **Output power limit (read-only)**. Editing
  still requires a verified control target and a fresh settings read.
- **Enduser grid power direction** ([#90](https://github.com/Phil-0805/hoymiles-home-assistant/issues/90)).
  In **Standard** mode, the storage live adapter corrects the grid sign when
  the measured PV, house load and battery power uniquely support the opposite
  sign. Grid import is positive and export is negative. Manual direction
  corrections take precedence. Diagnostics include the reported grid direction,
  the sign of the raw power value and whether the balance corrected it.
- Shared validation now handles settings command IDs, controller addresses and
  storage detection in device trees. Existing polling and command behavior is
  preserved.

To test #61, update through HACS, restart Home Assistant, and keep the existing
configuration. On a PV-only station with an unresolved inverter model, check
whether the read-only sensor shows the same limit as the official app. If it
does, leave the integration running overnight and check whether it can read
the setting again after Live data returns. Synthetic tests cover these paths.
Confirmation on an affected installation is pending.

To test #90, compare **Grid power** in Home Assistant with the official app
during both grid import and export. The issue's two reported power balances
are covered by synthetic tests. Confirmation on the HiOne-16T-G4 is pending.

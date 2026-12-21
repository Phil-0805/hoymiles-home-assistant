# v0.6.2b22

- **Standalone PV output limit** ([#61](https://github.com/Phil-0805/hoymiles-home-assistant/issues/61)).
  When S-Miles Home confirms that a station has no battery and its device tree
  contains exactly one inverter, Home Assistant can read the station's output
  limit even if the inverter model is unresolved. With output controls enabled,
  the confirmed value appears as **Output power limit (read-only)**. Editing
  still requires a verified control target and a fresh settings read.
- Shared validation now handles settings command IDs, controller addresses and
  storage detection in device trees. Existing polling and command behavior is
  preserved.

To test #61, update through HACS, restart Home Assistant, and keep the existing
configuration. On a PV-only station with an unresolved inverter model, check
whether the read-only sensor shows the same limit as the official app. If it
does, leave the integration running overnight and check whether it can read
the setting again after Live data returns. Synthetic tests cover these paths.
Confirmation on an affected installation is pending.

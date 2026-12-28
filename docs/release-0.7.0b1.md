# v0.7.0b1

- **Device discovery and removal.** Home and Installer check for inverters at
  most hourly while live data is available. Home can discover additions in
  validated PV and hybrid installations, including entries with write controls
  enabled. Home confirms the same replacement or departure on two scheduled
  reads. Once confirmed, retired inverters can be removed from their Home
  Assistant device page. Reload the entry after changing the storage setup.
- **Account setup and repairs.** Reconfigure lets you change the account,
  credentials, or app profile for the existing plant. Setup walks you through
  choosing a plant. Repairs explain when Installer needs the Home profile or
  when the official app requires an account action.
- **Experimental Enduser inverter operating mode.** The opt-in sensor reports
  the cloud mode for one supported storage inverter. The value describes the
  inverter's mode. Active backup supply and utility outages require separate
  signals. [Discussion #89](https://github.com/Phil-0805/hoymiles-home-assistant/discussions/89)
- **Quality checks.** All 37 integration modules are checked with strict mypy.
  The Config Flow has 100% line coverage. The integration's device lifecycle
  was exercised with synthetic responses using the Home Assistant device and
  entity registries. Physical device confirmation is pending.

Enable beta versions for this integration in HACS, select **v0.7.0b1**, and
restart Home Assistant. Existing plant entries can be retained. To report a
problem, include your app profile, device models, and a redacted diagnostic
export when available.

[Quality Scale audit](https://github.com/Phil-0805/hoymiles-home-assistant/blob/v0.7.0b1/docs/quality-scale.md)

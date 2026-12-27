# v0.6.2b19

This beta refactors how the integration interprets Live replies and confirms
Home settings. Existing entities and config entries can be used after updating.

- Live response interpretation runs separately from URI recovery and
  scheduling. The existing Enduser wait still allows station totals and
  background reads to run when due.
- Battery cutoffs and output power share mobile command status handling.
  Settings confirmation rechecks the original target and permissions before
  and after each read. A pending confirmation does not send the change again.
- The architecture diagrams describe the Live data path and shared account
  budget. CI checks the English and German translation structures and uses
  Ruff to check imports and undefined names.

After updating through HACS and restarting Home Assistant, compare Live data
and any enabled controls with the app. Follow the
[b19 device test plan](https://github.com/Phil-0805/hoymiles-home-assistant/blob/beta/v0.6.2/docs/testing-0.5.0.de.md#ger%C3%A4teabnahme-f%C3%BCr-v062b19)
for single-phase and multiphase output, battery cutoffs and Enduser wait cases.
Automated tests use synthetic data. Device feedback for this beta is pending.

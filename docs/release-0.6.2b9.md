# v0.6.2b9

## Setup and reconnection

- Enduser reconnection now verifies access through the same plant metadata as
  initial setup. The optional device tree is no longer needed to reconnect.
- Adding the same verified plant through a second account or a concurrent setup
  now stops before creating a duplicate entry. Existing entries and entity IDs
  are preserved.
- The setup forms explain each field. Manually entered plant IDs are kept as
  text until validation so a mistyped value cannot be rounded to another ID.

## Settings and reloads

- Refresh buttons now report failed reads in Home Assistant. If one setting in
  a batch fails, the successfully refreshed values remain available.
- Invalid inputs for supported controls report a localized validation error.
  Work-mode writes require a valid command ID before checking their status.
- Setup and reload now use Home Assistant's per-entry runtime storage. The
  German and English guides cover options and removal.

CI reports line coverage per integration module and uses the updated Hassfest
action from [Dependabot PR #69](https://github.com/Phil-0805/hoymiles-home-assistant/pull/69).

## Testing this beta

1. Update to **v0.6.2b9**, restart Home Assistant and keep your existing plant
   entries. Check that the existing entities, dashboards and automations still
   use the same entity IDs after a reload.
2. If Home Assistant requests reconnection for an Enduser entry, sign in again
   and check that the entry resumes updating.
3. If you already use settings refresh buttons, try a read-only refresh and
   compare the values with the Hoymiles app. Include the affected entity name,
   fixed diagnostic reason and HA version in any report.

Both CI Home Assistant versions were tested with synthetic cloud data. The
open Enduser battery-direction and AC battery device confirmations from b8
remain under investigation. [Previous beta notes](release-0.6.2b8.md)

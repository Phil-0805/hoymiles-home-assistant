# v0.6.2b18

## Live data and energy

- Enduser follows the server's wait interval even when the Live response
  contains no measurements. The next Live request uses the same address.
  Station totals continue to refresh during the wait, and missing readings
  do not contribute to calculated energy.
- With long Live intervals, station totals and background reads continue on
  their own schedules. If Live measurements are temporarily missing, the
  integration can start with independently validated station access.
- Changing the Enduser battery direction setting during the station's day
  pauses the calculated battery charge and discharge totals until local
  midnight. Household consumption continues independently.

## Controls and devices

- Settings writes recheck permission and the target immediately before
  sending. Confirmation stays bound to the same target. If the upper SOC
  limit is missing from action 83, the reported reserve SOC can still be
  displayed and the affected writes are disabled.
- Home can add PV input entities when a recovered inverter model identifies
  additional inputs. Installer registers inverter identity and model in the
  device registry. PV input measurements are supported for the Home profile.
- A temporary failure when checking whether a Home station has a battery can
  be retried twice on the existing schedule.

After updating through HACS and restarting Home Assistant, check that station
totals continue to update during a Live gap and that power readings return
when Live data resumes. The Enduser wait behavior was checked against the
Android app and tested with synthetic responses. Testing on a real installation
is still pending.

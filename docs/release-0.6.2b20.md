# v0.6.2b20

- **Enduser Live availability** ([#67](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67)).
  During a cloud-requested wait, Home Assistant can show the same station's last
  confirmed values for up to one minute from the time they were received. The
  entities expose `last_confirmed_at` while showing those values. Energy
  accumulation pauses until fresh readings return. After repeated wait-only
  replies over at least one minute, the integration checks the Live address
  once at its next scheduled poll.
- **HiFlow 800 output limit** ([#86](https://github.com/Phil-0805/hoymiles-home-assistant/issues/86)).
  A recognized standalone HF-800-WB can expose **Output power limit
  percentage** in S-Miles Home. The station must report the percentage
  control mode and return its current setting. With output controls enabled,
  the new entity accepts whole percentages from 2 to 100 and verifies changes
  by reading them back.

Update through HACS and restart Home Assistant. Existing configuration entries
can be reused. Synthetic tests cover both paths. Confirmation on the reported
stations is pending.

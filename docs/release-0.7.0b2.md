## PV inputs during a Live DNS failure

- Home stations with a known device tree keep polling PV input charts on the
  existing five-minute schedule when a Live request fails to resolve its
  hostname. The integration can still publish fresh chart readings, and
  values without fresh samples expire as usual. Live entities still report
  the refresh failure.
- Diagnostics distinguish DNS failures from other transport errors and
  identify whether a chart request also failed to resolve its hostname.
  Logs omit hostnames, URLs and resolver error text.

This addresses how the integration handles the DNS failure reported in
[#54](https://github.com/Phil-0805/hoymiles-home-assistant/issues/54#issuecomment-8287027993).
If both the Live and chart requests fail, new measurements become available
when the chart service can be reached again.

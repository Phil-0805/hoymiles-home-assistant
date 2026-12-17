# v0.6.2b16

## Enduser battery charging from solar at 0 W grid power

When the live flow list is valid but has no battery link, the integration can
now infer charging at 0 W grid power if solar production exceeds house load
and the surplus matches the reported battery power within the existing 10 W
and 1% limits. A reported battery direction still takes precedence.

The regression test uses the reported example of about 4,220 W solar
production, 3,840 W house load, and 383 W battery charging. It verifies
that Battery power reports +383 W and Battery energy charged today increases.

After updating through HACS and restarting Home Assistant, keep your current
power direction setting. While the battery is charging from solar at 0 W grid
power, compare Battery power with the Hoymiles display and check that Battery
energy charged today increases.

## Internal cleanup

The client selects its station routes and user agent when the account profile
is initialized. Home, Installer and Enduser keep a shared transport and account
request budget. Station access validation and background read scheduling have
their own methods in the coordinator.

Thanks to @pschaich69 for sharing the charging example and setup details.
[Issue #79](https://github.com/Phil-0805/hoymiles-home-assistant/issues/79)

# v0.6.2b8

## AC battery wake and sleep

Fixes a device-discovery gap that could leave both buttons unavailable.
The integration now looks for the main AC battery controller under both
documented device-tree branches. It still requires exactly one valid controller
and verifies the same controller with a fresh device-tree read before sending
a command. Diagnostics now include a fixed reason when the buttons are
unavailable. The fix was verified with synthetic trees and still needs
confirmation on the reported 4020-X/4020-S installation.
See [issue #65](https://github.com/Phil-0805/hoymiles-home-assistant/issues/65).

## Enduser battery direction

The standard diagnostics now show the interpreted battery flow direction
and the sign of the reported battery power before normalization. If Home
Assistant shows discharge during grid charging, download diagnostics during
the charge and compare them with the same-time power and direction in S-Miles
Home. If battery measurements disappear while the station remains connected,
an export during that gap can help identify why. The reported charging-direction
problem remains open. See [issue #67](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67).

The new diagnostics use fixed labels and omit device addresses and raw
cloud payloads. Updating through HACS requires a Home Assistant restart.
Keep the existing integration entry and its settings.

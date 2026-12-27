# v0.6.2b21

This beta addresses the recurring Enduser Live gaps reported in
[#67](https://github.com/Phil-0805/hoymiles-home-assistant/issues/67).
During a scheduled Live wait, Home Assistant can keep the last connected
readings visible until the next poll, up to five minutes from the original
reading. The entities expose the original `last_confirmed_at` timestamp.
Energy accumulation pauses while there are no fresh measurements.

The cloud still determines when the next Live request is due. Explicit
offline replies and failed refreshes clear the retained Live readings.

Update through HACS and restart Home Assistant. To test, watch the Connection
and Live sensors through several of the previously observed four-to-five-minute
cycles. Synthetic tests cover waits after a valid reading and replies carrying
only a delay. Confirmation on the affected station is pending.

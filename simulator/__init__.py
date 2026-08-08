"""SmartStock AI hardware simulator.

There are no physical devices in this project, so this package stands in
for them: it invents a fleet of vending machines, smart shelves and
warehouses, then drives the real backend over HTTP exactly as real
hardware would.

It is a *client* of the API, not a second way into the database. That
means running it also exercises the endpoints, and anything it cannot
express through the API is a gap in the API.
"""

"""Demand forecasting for SmartStock AI (M6).

Reads the transaction ledger through the API, turns it into an hourly
demand series per machine and product, forecasts the next stretch, and
raises low-stock alerts.

**The ledger records sales, not demand.** Those differ whenever a machine
runs dry: a customer who found an empty slot leaves no row behind. So
the observed series is *censored* — it is the minimum of true demand and
what stock allowed. A model fitted on it will under-forecast exactly the
machines that stock out most, which are the ones most in need of a good
forecast.

Nothing here pretends otherwise. `ml.data` reports how much of a series
sits at zero while stock was empty, so the bias is visible rather than
silently baked in. Fixing it properly means recording unmet demand at
the point of sale, which is a schema change and not this milestone's
job.
"""

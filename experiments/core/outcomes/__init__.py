"""Outcome library: the only core code that reads tracking rows after t or any event field.

* ``windows``  strict ``(tau, tau + H]`` row windows and period ends.
* ``labels``   possession-maintained box entry, regain (tracking possession), shot (event clock),
               period-end censoring and the per-reason accounting; ``join`` is the entry point.
* ``events``   event and pass loading and the outcome-blind event-clock offsets.

Every public entry point takes an ``OutcomeAccess`` and calls ``guards.devmode.require`` first:
outside a registered run, outcomes exist only for the development match. Feature code never
imports this package (``experiments/core/tests/test_isolation.py``).
"""

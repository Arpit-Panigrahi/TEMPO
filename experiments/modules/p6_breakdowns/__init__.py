"""P6 defensive breakdowns on the shared core (supersedes ``experiments/p6_breakdowns``).

Registered plan: results/p6_plan.md (unchanged). Runs only through the overnight batch runner:

    python -B -X utf8 -m experiments.core.batch --queue <queue.yaml>     # module: experiments.modules.p6_breakdowns

This ``__init__`` imports nothing, so importing ``features`` never loads outcome code.
"""

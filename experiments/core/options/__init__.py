"""Shared RTON option sets.

* ``keys``    ``OptionKey(match_id, frame, holder_id, config_hash)`` and the config hash.
* ``compute`` the option-set function (P3b's ``optionrun.option_set`` on the one-row snapshot).
* ``cache``   one append-only cache under ``cache/core/options/<config_hash>/<match_id>.jsonl``.
* ``demand``  the demand planner: the union of several modules' keys, so each set is computed once.
* ``migrate`` aliasing P6's existing option caches into the core cache without recomputation.
"""

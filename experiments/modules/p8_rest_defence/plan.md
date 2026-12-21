# P8 module plan (pointer)

The registered plan is **[results/p8_plan.md](../../../results/p8_plan.md)**, frozen together with `results/p8_frozen_config.json`. Every registered number lives in that frozen config; `config.json` here only points to it. Both files, this pointer and the module code directory are freeze paths: the batch runner refuses a registered run if any of them is uncommitted or changed.

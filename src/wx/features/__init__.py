"""Stage 4 -- causal feature tables for the day-before and day-of models.

Both models predict the SAME quantity: local-standard day D's official CLI
daily maximum (`wx.label`'s `tmax_f`). CLAUDE.md rule 1 -- nothing else is ever
the target, and the running observed max is a FEATURE here, never a label,
never a truncation bound.

They differ only in what they are allowed to see:

    day_before  cutoffs sweep D-1, event-driven (a new closed observation bin
                or a new NBM issuance), ending at local-standard midnight of D
    day_of      cutoffs at each hour of D from local-standard midnight, so the
                first row sees exactly what the day-before model's last row saw

Every column is computed strictly from data knowable at the row's own cutoff.
`availability.py` is the single place that decides what "knowable" means; read
it before touching anything else here.
"""

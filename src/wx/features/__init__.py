"""Stage 4: causal feature tables for the two models.

TWO MODELS, TWO CUTOFFS -- and that is the whole reason this is a package
rather than one function with a flag. A feature row for target local day D
freezes every input at its model's cutoff instant:

    day-before : local standard midnight opening day D. Observed features draw
                 on day D-1 and earlier; day D's own bins are never read.
    day-of     : an intraday local standard hour on day D (12, per the gate).
                 Observed features may read day D's bins up to the cutoff.

Building one undifferentiated table and splitting it later would be wrong: the
causal window differs, so the aggregation differs, and a column computed under
the looser cutoff would silently leak into the stricter model.
"""

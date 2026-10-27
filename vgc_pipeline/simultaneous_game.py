"""Experimental zero-sum joint-action solver; simulator/value search is not wired yet."""
import numpy as np


def solve(payoffs, iterations=4000):
    """Return average regret-matching strategies and a measurable equilibrium gap.

    Rows maximize the value; columns minimize it. Entries must already average
    independent simulated chance outcomes and legal hidden-state samples.
    This function neither constructs hidden states nor estimates battle values.
    """
    a = np.asarray(payoffs, dtype=np.float64)
    if a.ndim != 2 or min(a.shape) < 1 or not np.isfinite(a).all():
        raise ValueError('A finite nonempty payoff matrix is required')
    if not isinstance(iterations, int) or iterations < 1:
        raise ValueError('A positive iteration count is required')
    row_regret = np.zeros(a.shape[0]); col_regret = np.zeros(a.shape[1])
    row_sum = np.zeros(a.shape[0]); col_sum = np.zeros(a.shape[1])
    def strategy(regret):
        positive = np.maximum(regret, 0)
        return positive / positive.sum() if positive.sum() > 0 else np.full(len(regret), 1 / len(regret))
    for _ in range(iterations):
        p, q = strategy(row_regret), strategy(col_regret)
        value = float(p @ a @ q)
        row_regret += a @ q - value
        col_regret += value - p @ a
        row_sum += p; col_sum += q
    p, q = row_sum / iterations, col_sum / iterations
    lower, upper = float(np.min(p @ a)), float(np.max(a @ q))
    return {'row_strategy':p.tolist(), 'column_strategy':q.tolist(),
            'value':float(p @ a @ q), 'lower_bound':lower, 'upper_bound':upper,
            'equilibrium_gap':max(0., upper - lower), 'iterations':iterations}

"""Exact pair-level parity for the shared production matcher."""
import random

import pytest

from picture_capture.quality.ordered_marker_matching import match_ordered_markers


def _historical_pairs(n, m, edges):
    """Frozen full-table recurrence: also checks deterministic tie behavior."""
    allowed = {}
    for cost, left, right in edges:
        key = (left, right)
        allowed[key] = min(float(cost), allowed.get(key, float("inf")))
    best = [[(0, 0.0)] * (m + 1) for _ in range(n + 1)]
    moves = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            chosen, move = best[i - 1][j], 1
            if best[i][j - 1] > chosen:
                chosen, move = best[i][j - 1], 2
            distance = allowed.get((i - 1, j - 1))
            if distance is not None:
                candidate = (best[i - 1][j - 1][0] + 1, best[i - 1][j - 1][1] - distance)
                if candidate > chosen:
                    chosen, move = candidate, 3
            best[i][j], moves[i][j] = chosen, move
    result = []
    i, j = n, m
    while i and j:
        if moves[i][j] == 3:
            result.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif moves[i][j] == 1:
            i -= 1
        else:
            j -= 1
    return result[::-1]


@pytest.mark.parametrize("weight", [0, 1, 2])
def test_all_three_by_three_graphs_preserve_exact_ties(weight):
    for mask in range(512):
        edges = [(weight * abs(i - j), i, j) for i in range(3) for j in range(3)
                 if mask & (1 << (3 * i + j))]
        assert match_ordered_markers(3, 3, iter(edges)) == _historical_pairs(3, 3, edges)


def test_random_rectangular_and_duplicate_edges():
    rng = random.Random(20261226)
    for _ in range(500):
        n, m = rng.randrange(0, 24), rng.randrange(0, 24)
        edges = [(rng.choice([0, .1, .2, 1, 2, 4.5]), i, j)
                 for i in range(n) for j in range(m) if rng.random() < .3]
        if edges:
            edges.extend(rng.choices(edges, k=3))
            rng.shuffle(edges)
        assert match_ordered_markers(n, m, edges) == _historical_pairs(n, m, edges)


def test_no_edges_and_validation_still_consumes_nonempty_inputs():
    assert match_ordered_markers(100_000, 100_000, iter(())) == []
    with pytest.raises(ValueError, match="outside"):
        match_ordered_markers(3, 3, iter([(0, 3, 0)]))
    with pytest.raises(ValueError, match="finite"):
        match_ordered_markers(3, 3, iter([(0, 0, 0), (float("nan"), 1, 1)]))


def test_large_rectangular_dense_neighborhood():
    n, m = 400, 450
    edges = [(abs(i - j), i, j) for i in range(n)
             for j in range(max(0, i - 3), min(m, i + 4))]
    assert match_ordered_markers(n, m, edges) == [(i, i) for i in range(n)]

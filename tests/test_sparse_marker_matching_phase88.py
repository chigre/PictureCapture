"""Sparse and dense marker alignment retain exact deterministic pair semantics."""
import random

import pytest

from picture_capture.quality.ordered_marker_matching import match_ordered_markers


def _dense_reference(n, m, edges):
    allowed = {}
    for distance, i, j in edges:
        allowed[i, j] = min(float(distance), allowed.get((i, j), float("inf")))
    scores = [[(0, 0.0)] * (m + 1) for _ in range(n + 1)]
    moves = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            score, move = scores[i - 1][j], 1
            if scores[i][j - 1] > score:
                score, move = scores[i][j - 1], 2
            if (i - 1, j - 1) in allowed:
                count, cost = scores[i - 1][j - 1]
                candidate = count + 1, cost - allowed[i - 1, j - 1]
                if candidate > score:
                    score, move = candidate, 3
            scores[i][j], moves[i][j] = score, move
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


@pytest.mark.parametrize("weight", [0, 1, 2, .1])
def test_sparse_and_dense_all_small_graphs(weight):
    for mask in range(512):
        edges = [(weight * abs(i - j), i, j) for i in range(3) for j in range(3)
                 if mask & (1 << (i * 3 + j))]
        expected = _dense_reference(3, 3, edges)
        assert match_ordered_markers(3, 3, edges) == expected
        # Empty trailing rows/columns cannot add a match; the padded shape
        # exercises the sparse branch even on a fully connected 3x3 graph.
        assert match_ordered_markers(1000, 1000, iter(edges)) == expected


def test_sparse_random_fractional_duplicate_and_overflow_costs():
    rng = random.Random(20261227)
    for _ in range(500):
        n, m = rng.randrange(1, 22), rng.randrange(1, 22)
        density = rng.choice([.05, .2, .5, .9])
        costs = [0, .1, .2, .3, 1, 2, 10, 1e300, 1e308]
        edges = [(rng.choice(costs), i, j) for i in range(n) for j in range(m)
                 if rng.random() < density]
        if edges:
            edges.extend(rng.choices(edges, k=3))
            rng.shuffle(edges)
        expected = _dense_reference(n, m, edges)
        assert match_ordered_markers(n, m, edges) == expected
        assert match_ordered_markers(1000, 1000, iter(edges)) == expected


def test_sparse_active_indices_do_not_require_full_grid():
    n = 10**9
    edges = [(0, 10, 10), (1, 100, 200), (0, n - 1, n - 1),
             (0, 10, 200), (1, 100, 10)]
    assert match_ordered_markers(n, n, iter(edges)) == [(10, 10), (100, 200), (n - 1, n - 1)]


def test_sparse_validation_and_dense_ties_are_not_relaxed():
    with pytest.raises(ValueError, match="outside"):
        match_ordered_markers(1000, 1000, [(0, 0, 0), (0, 1000, 0)])
    with pytest.raises(ValueError, match="finite"):
        match_ordered_markers(1000, 1000, [(0, 0, 0), (float("nan"), 1, 1)])
    edges = [(0, i, j) for i in range(20) for j in range(30)]
    assert match_ordered_markers(20, 30, edges) == [(i, i) for i in range(20)]

"""Stable order-preserving one-to-one alignment of dictionary entry markers.

All callers provide *reading-order-sorted* sequences (column then canonical V).
Use maximum cardinality first, then minimum total positional displacement;
nearest-first greedy matching can lose valid entries on dense dictionary pages.
No OCR dependency, no scipy dependency, no mutation of entry objects.
"""
from __future__ import annotations

from collections.abc import Iterable


def match_ordered_markers(
    left_count: int,
    right_count: int,
    edges: Iterable[tuple[int | float, int, int]],
) -> list[tuple[int, int]]:
    """Return (left_index, right_index) pairs in monotonically increasing order.

    Edges carry (absolute_distance, left_index, right_index), and should only
    include same-column pairs within the caller's explicit tolerance. This
    permits mode-specific CJK/regular matching windows without hidden policy.

    The dynamic program optimizes (number of pairs, -sum(distance)). If both
    values tie, skipping the later right-hand observation is preferred, giving
    a stable result without depending on dictionary iteration order.
    """
    n, m = int(left_count), int(right_count)
    if n < 0 or m < 0:
        raise ValueError("Marker counts must be nonnegative")
    if not n or not m:
        return []

    allowed: dict[tuple[int, int], float] = {}
    for cost, left, right in edges:
        left, right = int(left), int(right)
        if not (0 <= left < n and 0 <= right < m):
            raise ValueError("Marker edge index outside its sequence")
        cost = float(cost)
        if not 0 <= cost < float("inf"):
            raise ValueError("Marker distance must be finite and nonnegative")
        key = (left, right)
        allowed[key] = min(cost, allowed.get(key, float("inf")))

    if not allowed:
        return []

    # Sparse pages have few valid edges relative to the full Cartesian grid.
    # A prefix-max Fenwick tree over *active* right indices evaluates exactly
    # the same recurrence at the allowed match cells. Batch updates by left
    # index so no chain can match the same left observation twice. On equal
    # scores the dense traceback prefers skip-left, then skip-right, then
    # match: equivalently prefer the smallest final (left, right) indices,
    # with the preceding chain already selected by the same rule.
    # Retain the dense path for dense graphs, where the tree overhead can
    # outweigh the saved cells. This heuristic does not change the objective.
    if len(allowed) * (8 * max(1, min(m, len(allowed)).bit_length())) < n * m:
        rights = sorted({j for _, j in allowed})
        ranks = {j: k + 1 for k, j in enumerate(rights)}
        # Node zero is the empty chain. Each other node stores its edge,
        # predecessor, and a comparison key: score, then earliest last edge.
        keys = [(0, 0.0, 0, 0)]
        links = [0]
        pairs = [(-1, -1)]
        tree = [0] * (len(rights) + 1)

        def query(rank):
            best = 0
            while rank:
                node = tree[rank]
                if keys[node] > keys[best]:
                    best = node
                rank -= rank & -rank
            return best

        def update(rank, node):
            while rank < len(tree):
                if keys[node] > keys[tree[rank]]:
                    tree[rank] = node
                rank += rank & -rank

        pending = []
        previous_left = -1
        for (i, j), distance in sorted(allowed.items()):
            if i != previous_left:
                for rank, node in pending:
                    update(rank, node)
                pending.clear()
                previous_left = i
            rank = ranks[j]
            parent = query(rank - 1)
            count, neg_cost, _, _ = keys[parent]
            keys.append((count + 1, neg_cost - distance, -i, -j))
            links.append(parent)
            pairs.append((i, j))
            pending.append((rank, len(keys) - 1))
        for rank, node in pending:
            update(rank, node)
        best = query(len(rights))
        result = []
        while best:
            result.append(pairs[best])
            best = links[best]
        return result[::-1]

    # Only the previous and current score rows are needed to choose a move.
    # Retain one byte per cell for exact traceback, preserving score ordering,
    # strict comparisons and the original tie-breaking behavior. The DP time
    # remains quadratic, but the full Python-object score grid is eliminated.
    prior = [(0, 0.0)] * (m + 1)
    moves = [bytearray(m + 1) for _ in range(n + 1)]
    for i in range(1, n + 1):
        current = [(0, 0.0)] * (m + 1)
        row_moves = moves[i]
        for j in range(1, m + 1):
            # 1=skip left; 2=skip right; 3=match.
            chosen = prior[j]
            move = 1
            if current[j - 1] > chosen:
                chosen, move = current[j - 1], 2
            distance = allowed.get((i - 1, j - 1))
            if distance is not None:
                candidate = (
                    prior[j - 1][0] + 1,
                    prior[j - 1][1] - distance,
                )
                if candidate > chosen:
                    chosen, move = candidate, 3
            current[j], row_moves[j] = chosen, move
        prior = current

    result: list[tuple[int, int]] = []
    i, j = n, m
    while i and j:
        move = moves[i][j]
        if move == 3:
            result.append((i - 1, j - 1))
            i -= 1
            j -= 1
        elif move == 1:
            i -= 1
        else:
            j -= 1
    result.reverse()
    return result

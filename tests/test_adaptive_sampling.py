from itertools import combinations

import pytest

from picture_capture.profile.adaptive_sampling import (
    STAGES, parity_counts, partition_selected_pages, representative_page_indices,
)


def test_suggestion_retains_rare_parity():
    eligible = list(range(0, 200, 2)) + [5, 45, 101]
    selected = representative_page_indices(eligible)
    assert len(selected) == 18 and len(set(selected)) == 18
    assert {5, 45, 101}.issubset(selected)
    assert selected[0] == 0 and selected[-1] == 198


@pytest.mark.parametrize("n_even,n_odd", [(0, 30), (30, 0), (30, 1), (2, 30), (10, 10), (4, 5)])
def test_suggestion_budget_and_coverage(n_even, n_odd):
    eligible = list(range(0, n_even * 2, 2)) + list(range(1, n_odd * 2, 2))
    result = representative_page_indices(reversed(eligible))
    assert len(result) == min(18, len(eligible))
    assert result == sorted(set(result)) and set(result) <= set(eligible)
    assert sum(i % 2 == 0 for i in result) >= min(3, n_even)
    assert sum(i % 2 == 1 for i in result) >= min(3, n_odd)


def test_split_preserves_existing_when_already_balanced():
    assert partition_selected_pages(range(9), dict(enumerate(range(9)))) == {
        "discovery": [0, 3, 6], "calibration": [1, 4, 7], "holdout": [2, 5, 8]}


def test_split_uses_original_archive_indices_not_record_positions():
    original = dict(enumerate([11, 0, 2, 13, 4, 6, 15, 8, 10]))
    splits = partition_selected_pages(range(9), original)
    assert all(row == {"even": 2, "odd": 1} for row in parity_counts(splits, original).values())
    assert sorted(i for row in splits.values() for i in row) == list(range(9))


def test_all_small_selection_patterns_are_balanced_and_disjoint():
    for selected in combinations(range(13), 9):
        original = {i: i for i in selected}
        splits = partition_selected_pages(selected, original)
        assert set(splits) == set(STAGES)
        assert sorted(i for row in splits.values() for i in row) == list(selected)
        assert max(map(len, splits.values())) - min(map(len, splits.values())) <= 1
        counts = parity_counts(splits, original)
        for parity in ("even", "odd"):
            if sum(row[parity] for row in counts.values()) >= 3:
                assert all(row[parity] for row in counts.values())


def test_invalid_selection_and_source_indices():
    with pytest.raises(ValueError):
        representative_page_indices([0, 0])
    with pytest.raises(ValueError):
        partition_selected_pages([0, 1], {0: 42, 1: 42})
    with pytest.raises(ValueError):
        partition_selected_pages([0, 1], {0: True, 1: 42})

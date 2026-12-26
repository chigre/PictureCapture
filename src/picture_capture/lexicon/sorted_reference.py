"""Read-only indices for proven canonical, strictly increasing reference lists.

Only the review index owner may call compact_sorted_indices after its full
canonical/uniqueness/order proof. Arbitrary dictionaries use the general index.
The immutable tuple owns its references independently of project mutations.
"""
from __future__ import annotations

from bisect import bisect_left
from collections.abc import Mapping


class _SortedLookup(Mapping):
    __slots__ = ("_keys", "_occurrences")

    def __init__(self, keys: tuple[str, ...], *, occurrences: bool):
        self._keys = keys
        self._occurrences = occurrences

    def __len__(self):
        return len(self._keys)

    def __iter__(self):
        return iter(self._keys)

    def __getitem__(self, key):
        if not isinstance(key, str):
            raise KeyError(key)
        index = bisect_left(self._keys, key)
        if index == len(self._keys) or self._keys[index] != key:
            raise KeyError(key)
        return [index] if self._occurrences else index


def compact_sorted_indices(words):
    keys = tuple(words)
    return (keys, _SortedLookup(keys, occurrences=False),
            _SortedLookup(keys, occurrences=True), keys, range(len(keys)))

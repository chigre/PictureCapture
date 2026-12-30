from collections import deque
from dataclasses import dataclass, replace
from itertools import product

import pytest
from picture_capture.ui.native_commit_witness import matches_native_damage, take_native_commit_batch


@pytest.mark.parametrize('observed,committed,expected', [
    ('啁�尾', '啁𠯩尾', True), ('啁?尾', '啁𠯩尾', True),
    ('啁??尾', '啁𠯩尾', True), ('啁��尾', '啁𠯩尾', True),
    ('𠯩?��', '𠯩𨤆𠯩', True), ('?𠯩', '𨤆𠯩', True),
    ('前?？', '前𠯩？', True), ('前??', '前𠯩?', True),
    ('𠯩', '𠯩', False), ('前尾', '前𠯩尾', False),
    ('前X尾', '前𠯩尾', False), ('前?后', '前𠯩尾', False),
    ('前???尾', '前𠯩尾', False), ('前?�尾', '前𠯩尾', False),
    ('??', '汉字', False), ('?', '𠯩𨤆', False),
    ('?'*257, '𠯩'*257, False), ('', '', False),
])
def test_damage(observed, committed, expected):
    assert matches_native_damage(observed, committed) is expected


def test_exhaustive_small_renderings():
    for committed in ('𠯩𨤆', '𠯩?𨤆', '啁𠯩𨤆�'):
        alternatives = [(ch,) if ord(ch) <= 0xffff else (ch, '?', '??', '�', '��') for ch in committed]
        valid = {''.join(parts) for parts in product(*alternatives)} - {committed}
        for observed in valid:
            assert matches_native_damage(observed, committed)
        for n in range(1, min(6, 2*len(committed))+1):
            for parts in product('𠯩𨤆?��啁X', repeat=n):
                observed = ''.join(parts)
                assert matches_native_damage(observed, committed) == (observed in valid)


@dataclass(frozen=True)
class Commit:
    text: str
    source: str
    created_at: float
    target_hwnd: int
    previous: object
    native_focus_hwnd: int
    allow_dropped: bool = True


def test_batch_preserves_order_and_witness():
    first = Commit('𠯩', 'wm_char', 10., 42, object(), 100)
    second = replace(first, text='𨤆', created_at=10.003)
    third = replace(first, text='𠯩', created_at=10.006)
    q = deque((first, second, third))
    batch = take_native_commit_batch(q)
    assert batch.text == '𠯩𨤆𠯩' and batch.previous is first.previous
    assert batch.created_at == third.created_at and not q


@pytest.mark.parametrize('change', [dict(source='ime'), dict(allow_dropped=False),
    dict(target_hwnd=43), dict(native_focus_hwnd=200), dict(previous=object()),
    dict(created_at=10.04), dict(created_at=9.99), dict(text='𠯩𨤆')])
def test_batch_stops_at_unrelated_message(change):
    first = Commit('𠯩', 'wm_char', 10., 42, object(), 100)
    second = replace(first, **change)
    q = deque((first, second))
    assert take_native_commit_batch(q) is first and list(q) == [second]

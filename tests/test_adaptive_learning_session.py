from dataclasses import dataclass

import pytest

from picture_capture.profile.adaptive_learning_session import (
    ProjectLearningSession, split_confirmed_pages, _gate, _totals,
)


def test_splits_are_fixed_disjoint_and_interleaved():
    result=split_confirmed_pages(range(9),20)
    assert result==dict(discovery=[0,3,6],calibration=[1,4,7],holdout=[2,5,8])
    with pytest.raises(ValueError):
        split_confirmed_pages([0]*9,20)
    with pytest.raises(ValueError):
        split_confirmed_pages(range(8),20)


def test_gate_needs_enough_reference_and_rejects_partial():
    row=dict(tp=12,fp=0,fn=0,unresolved=12,ambiguous=0,partial=False)
    assert _gate(_totals([row]*3))
    assert not _gate(_totals([row]*2))
    assert not _gate(_totals([row,row,dict(row,partial=True)]))
    assert not _gate(_totals([row,row,dict(row,ambiguous=1)]))


@dataclass
class Settings:
    character_height:int=32


def test_freeze_before_holdout_and_no_recommendation_on_stop(tmp_path,monkeypatch):
    session=ProjectLearningSession([tmp_path/f"{i}.png" for i in range(9)],range(9),Settings())
    with pytest.raises(RuntimeError):
        session.step(("holdout",2))
    session._discover()
    report=session.report(stopped=True)
    assert not report["complete"] and report["recommended_bundle"] is None
    assert session.phase=="abstain"
    assert session.step(session.plan[0])["status"]=="skipped"
    with pytest.raises(RuntimeError):
        session.step(session.plan[0])

"""Synthetic clustered statistics; no real page effect claims."""
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import pytest
from study_paired_project_effects import summarize


def make(projects, *, blank=False):
    pages = []
    for i in range(projects):
        for j in range(i+1):
            for config in ("baseline", "variant"):
                tp, fp, fn = (0,0,0) if blank else (
                    (2,1,1) if config == "baseline" else (3,0,0))
                pages.append(dict(project=str(i),page=str(j),config=config,
                                  split="development",stratum="latin",tp=tp,fp=fp,fn=fn))
    return {"pages":pages}


def test_cluster_bootstrap_pairs_projects_and_is_reproducible():
    data = make(5)
    result = summarize(data)
    assert result == summarize({"pages":list(reversed(data["pages"]))})
    group = result["groups"][0]
    assert group["projects"] == 5 and group["pages"] == 15
    assert group["delta_counts"] == {"tp":15,"fp":-15,"fn":-15}
    assert group["paired_deltas"]["f1"]["point"] == pytest.approx(1/3)
    assert group["paired_deltas"]["f1"]["interval_95"] == pytest.approx([1/3,1/3])
    assert group["paired_deltas"]["f1"]["valid_draws"] == 2000


def test_many_pages_from_one_project_do_not_supply_independent_clusters():
    group = summarize(make(4))["groups"][0]
    assert group["pages"] == 10
    assert group["paired_deltas"]["f1"]["status"] == "insufficient_projects"
    assert group["paired_deltas"]["f1"]["interval_95"] is None


def test_blank_pages_do_not_create_perfect_scores():
    group = summarize(make(5,blank=True))["groups"][0]
    assert group["paired_deltas"]["recall"]["point"] is None
    assert group["paired_deltas"]["recall"]["status"] == "undefined_point"
    assert group["paired_deltas"]["recall"]["valid_draws"] == 0


@pytest.mark.parametrize("fault",["duplicate","missing","stratum","negative"])
def test_unbalanced_or_invalid_counts_are_rejected(fault):
    data = make(2)
    if fault == "duplicate":
        data["pages"].append(dict(data["pages"][0]))
    elif fault == "missing":
        data["pages"].pop()
    elif fault == "stratum":
        data["pages"][1]["stratum"] = "cjk"
    else:
        data["pages"][0]["fp"] = -1
    with pytest.raises(ValueError):
        summarize(data)

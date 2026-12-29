"""Adaptive configuration is declarative, review-only and content-addressed."""
import json

import pytest

from picture_capture.profile.adaptive_bundle import (
    create_bundle, make_model, read_bundle, validate_review_rule,
)
from test_ordinary_attribute_pair_layout import fixture


def test_bundle_rejects_mutation_duplicates_and_activation():
    image,profile=fixture()
    image.close()
    cfg={"version":1,"enabled":False,"threshold":.76,"profile":profile}
    first=make_model("attribute_pair",cfg)
    review=make_model("row_review",{"rule":[{"feature":"leading_height","op":"gt","threshold":1.8}]})
    bundle=create_bundle([first,review])
    assert read_bundle(json.dumps(bundle).encode())==bundle
    cfg["threshold"]=.90
    assert first["payload"]["threshold"]==.76
    with pytest.raises(ValueError):
        create_bundle([first,first])
    with pytest.raises(ValueError):
        make_model("attribute_pair",dict(cfg,enabled=True))
    with pytest.raises(ValueError):
        read_bundle(json.dumps(dict(bundle,mode="automatic")).encode())
    bundle["models"][0]["payload"]["threshold"]=.80
    with pytest.raises(ValueError):
        read_bundle(json.dumps(bundle).encode())


@pytest.mark.parametrize("rule",[
    [],[{"feature":"unknown","op":"gt","threshold":1}],
    [{"feature":"leading_height","op":"eval","threshold":1}],
    [{"feature":"leading_height","op":"gt","threshold":True}],
    [{"feature":"leading_height","op":"gt","threshold":float("inf")}],
])
def test_invalid_rule_terms(rule):
    with pytest.raises(ValueError):
        validate_review_rule(rule)


def test_nonfinite_and_duplicate_json_are_rejected():
    for raw in (b'{"format":1,"format":2}',b'{"x":NaN}'):
        with pytest.raises(ValueError):
            read_bundle(raw)

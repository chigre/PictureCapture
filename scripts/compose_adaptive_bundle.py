#!/usr/bin/env python3
"""Compose disabled Adaptive Profile study/config JSONs into one review bundle."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
from picture_capture.profile.adaptive_import import MAX_REPORT_BYTES, merge_imports


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output",type=Path)
    parser.add_argument("inputs",type=Path,nargs="+")
    args=parser.parse_args()
    raw=[]
    for path in args.inputs:
        with path.open("rb") as stream:
            raw.append(stream.read(MAX_REPORT_BYTES+1))
    bundle=merge_imports(raw)
    with args.output.open("x",encoding="utf-8") as stream:
        json.dump(bundle,stream,ensure_ascii=False,indent=2,allow_nan=False)
    print(bundle["sha256"])


if __name__=="__main__":
    main()

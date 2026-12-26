#!/usr/bin/env python3
"""Optional local Chromium smoke test for the offline annotation UI.

Requires Playwright and Chromium. Uses synthetic source image and UTF-16
PDIC, actual renderer, about:blank/set_content and the actual study runner.
Not a required dependency of the production app or default pytest suite.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw

from render_existing_marker_review import render
from prepare_existing_marker_plan import build_plan
from run_existing_marker_study import run


def main():
    from playwright.sync_api import expect, sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="optional installed browser executable")
    args = parser.parse_args()
    with TemporaryDirectory(prefix="pc-review-smoke-") as temp, sync_playwright() as p:
        root = Path(temp)
        image_path, pdic_path = root/"page.png", root/"page.pdic"
        with Image.new("L", (200, 240), 255) as image:
            draw = ImageDraw.Draw(image)
            draw.rectangle((15, 40, 84, 60), fill=0)
            draw.rectangle((15, 90, 84, 110), fill=0)
            image.save(image_path)
        pdic_path.write_bytes("啁𠯩#15#32\n第二#15#82\n".encode("utf-16"))
        original = {path: path.read_bytes() for path in (image_path, pdic_path)}
        html = render(image_path, pdic_path, project="book", page="001",
                      split="development", transform="identity")
        browser = p.chromium.launch(executable_path=args.chromium, headless=True)
        try:
            page = browser.new_page(viewport={"width": 1350, "height": 1000}, accept_downloads=True)
            errors, requests = [], []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.on("request", lambda request: requests.append(request.url))
            page.on("dialog", lambda dialog: dialog.accept())

            def open_page():
                page.goto("about:blank")
                page.set_content(html)
                expect(page.locator("#word")).to_have_text("啁𠯩")

            def fields():
                return page.locator("#fields input")

            def pick(which, y):
                page.locator("#"+which).click()
                xy = page.locator("#canvas").evaluate(
                    """(el,y)=>{const p=new DOMPoint(40,y+0.01).matrixTransform(el.getScreenCTM());
                    return {x:Math.ceil(p.x),y:Math.ceil(p.y)}}""", y)
                page.mouse.click(xy["x"], xy["y"])

            def download(button):
                with page.expect_download() as info:
                    page.locator("#"+button).click()
                return json.loads(Path(info.value.path()).read_text(encoding="utf-8"))

            def restore(doc):
                page.locator("#restore").set_input_files({
                    "name": "draft.json", "mimeType": "application/json",
                    "buffer": json.dumps(doc).encode(),
                })
                expect(page.locator("#restore")).to_have_value("")
                expect(page.locator("#restore")).to_be_enabled()

            def progress(n):
                assert page.locator("#progress").inner_text().startswith(f"已确认 {n} / 2")

            open_page()
            for i, value in enumerate(["left", "26", "10", "110", "0", "240"]):
                fields().nth(i).fill(value)
            page.locator("#zoom").fill("150")
            pick("pickMin", 37)
            pick("pickMax", 38)
            assert fields().nth(6).input_value() == "37"
            assert fields().nth(7).input_value() == "38"
            page.locator("#confirm").click()
            progress(1)
            page.locator("#next").click()
            page.locator("#reuse").click()
            assert fields().nth(0).input_value() == "left"
            assert fields().nth(6).input_value() == ""
            pick("pickMin", 87)
            page.locator("#reviewer").fill("tester")
            draft = download("draft")
            assert draft["review_session"] == {"version": 1, "confirmed": [0], "index": 1}
            assert not draft["complete_page_reviewed"]
            open_page()
            restore(draft)
            progress(1)
            assert page.locator("#word").inner_text() == "第二"
            assert fields().nth(6).input_value() == "87"
            assert fields().nth(7).input_value() == ""
            assert not page.locator("#attest").is_checked()
            assert page.locator("#finish").is_disabled()
            for mutate in (
                lambda d: d.update(image_sha256="c"*64),
                lambda d: d["markers"][1].update(word="wrong"),
                lambda d: d["review_session"].update(confirmed=[0, 1]),
                lambda d: d["review_session"].update(index=9),
                lambda d: d["markers"][1].update(line_height=True),
                lambda d: d.update(complete_page_reviewed=True),
            ):
                invalid = deepcopy(draft)
                mutate(invalid)
                restore(invalid)
                assert "恢复失败" in page.locator("#status").inner_text()
                progress(1)
                assert fields().nth(6).input_value() == "87"
                assert page.locator("#word").inner_text() == "第二"
            pick("pickMax", 88)
            page.locator("#confirm").click()
            progress(2)
            assert page.locator("#finish").is_disabled()
            page.locator("#attest").check()
            assert page.locator("#finish").is_enabled()
            complete = download("finish")
            assert complete["complete_page_reviewed"]
            assert complete["label_source"] == "independent_manual_review"
            assert "review_session" not in complete
            assert [r["acceptable_y"] for r in complete["markers"]] == [[37, 38], [87, 88]]
            ref_path = root/"reference.json"
            ref_path.write_text(json.dumps(complete), encoding="utf-8")
            settings_path = root/"effective.json"
            settings_path.write_text(json.dumps({
                "separator_y_max_shift_ratio": .45, "paddle_separator_search_ratio": .30,
                "paddle_separator_safety_px": 2, "paddle_separator_roi_width_ratio": 100.,
                "paddle_separator_column_margin": 0, "paddle_separator_band_radius": 2,
            }), encoding="utf-8")
            plan = build_plan(image_path, pdic_path, ref_path, settings_path,
                              [{"name": "baseline", "overrides": {}},
                               {"name": "gap4", "overrides": {"paddle_separator_safety_px": 4}}],
                              revision="synthetic-browser-smoke", max_steps=5)
            plan_path = root/"plan.json"
            plan_path.write_text(json.dumps(plan), encoding="utf-8")
            report = run(plan_path)
            baseline, variant = [c["trajectory"] for c in report["configurations"]]
            assert [r["final_y"] for r in baseline["markers"]] == [38, 88]
            assert [r["final_y"] for r in variant["markers"]] == [36, 86]
            assert baseline["final_in_range"] == 2 and variant["final_in_range"] == 0
            assert all(path.read_bytes() == raw for path, raw in original.items())
            page.locator("#reviewer").fill("other")
            assert page.locator("#finish").is_disabled()
            page.locator("#attest").check()
            fields().nth(7).fill("89")
            progress(1)
            assert page.locator("#finish").is_disabled()
            assert not errors, errors
            assert not [u for u in requests if u.startswith(("http:", "https:"))], requests
            print("Offline review browser-to-study smoke passed")
        finally:
            browser.close()


if __name__ == "__main__":
    main()

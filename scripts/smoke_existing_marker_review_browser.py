#!/usr/bin/env python3
"""Optional local Chromium smoke test for the offline annotation UI.

Requires Playwright and an available Chromium browser. Uses synthetic payload
and about:blank/set_content (no local server or network, no project data).
Not a required dependency of the production app or default pytest suite.
"""
from __future__ import annotations

import argparse
import base64
from copy import deepcopy
import io
import json
from pathlib import Path

from PIL import Image


def main():
    from playwright.sync_api import expect, sync_playwright

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--chromium", help="optional installed browser executable")
    args = parser.parse_args()
    with Image.new("L", (200, 240), 255) as image:
        buffer = io.BytesIO()
        image.save(buffer, format="PNG")
    rows = [dict(pdic_index=i, id=f"pdic-{i:06d}", word=word,
                 source_xy=[15, y], canonical_xy_for_review=[15, y],
                 lane=None, line_height=None, column_left=None, column_right=None,
                 lower_bound=None, upper_bound=None, acceptable_y=None)
            for i, (word, y) in enumerate([("啁𠯩", 32), ("第二", 82)])]
    reference = dict(format="picture-capture-existing-marker-reference-v1",
                     project="book", page="001", split="development", reviewer="",
                     label_source=None, complete_page_reviewed=False,
                     image_sha256="a"*64, pdic_sha256="b"*64,
                     source_size=[200, 240], transform="identity", markers=rows)
    payload = dict(reference=reference, width=200, height=240,
                   image="data:image/png;base64," + base64.b64encode(buffer.getvalue()).decode())
    encoded = base64.b64encode(json.dumps(payload).encode()).decode()
    html = Path(__file__).with_name("existing_marker_review.html").read_text(encoding="utf-8")
    html = html.replace("__PAYLOAD__", encoded)
    with sync_playwright() as p:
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
            page.locator("#reviewer").fill("other")
            assert page.locator("#finish").is_disabled()
            page.locator("#attest").check()
            fields().nth(7).fill("89")
            progress(1)
            assert page.locator("#finish").is_disabled()
            assert not errors, errors
            assert not [u for u in requests if u.startswith(("http:", "https:"))], requests
            print("Offline review browser smoke passed")
        finally:
            browser.close()


if __name__ == "__main__":
    main()

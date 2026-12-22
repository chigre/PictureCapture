"""Manual review selection, variant exclusion and sidecar override reads.

Pure in-memory mutation and read-only sidecar ingestion. Legacy core supplies
current manual-selection path resolver and JSON decoder at every invocation.
"""
from __future__ import annotations
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any


def enforce_position_variant_exclusivity(review_candidates: list[dict[str, Any]]) -> int:
    """Ensure at most one Y variant is selected for each physical headword."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for item in review_candidates:
        group_id = str(item.get("position_group_id", ""))
        if group_id:
            groups.setdefault(group_id, []).append(item)
    changed = 0
    for rows in groups.values():
        selected = [row for row in rows if row.get("selected")]
        if len(selected) <= 1:
            continue
        # A manually chosen variant wins; otherwise keep the refined default.
        manual = [row for row in selected if row.get("manual_override")]
        if manual:
            keeper = manual[-1]
        else:
            keeper = next((row for row in selected if row.get("position_variant") == "refined"), selected[0])
        for row in selected:
            if row is keeper:
                continue
            row["selected"] = False
            changed += 1
    return changed


def load_manual_selection_overrides(cache_path: Path | None, *, path_fn: Any, json_loads_fn: Any) -> dict[str, dict[str, Any]]:
    if cache_path is None:
        return {}
    path = path_fn(cache_path)
    if not path.exists():
        return {}
    try:
        raw = json_loads_fn(path.read_text(encoding="utf-8"))
        overrides = raw.get("overrides", {}) if isinstance(raw, dict) else {}
        return {str(k): dict(v) for k, v in overrides.items() if isinstance(v, dict)}
    except Exception:
        return {}


def _candidate_index(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    index = defaultdict(list)
    for row in rows:
        if isinstance(row, dict) and row.get("candidate_id"):
            index[str(row["candidate_id"])].append(row)
    return index


def _manual_replay_error(reason: str) -> RuntimeError:
    return RuntimeError(
        f"人工校对保护：{reason}；本页未重新发布，请保留现有PDIC和人工选择文件并核对候选。"
    )


def _read_optional_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _source_xy(row: dict[str, Any]) -> tuple[int, int] | None:
    x, y = row.get("source_x"), row.get("source_y")
    if type(x) is int and type(y) is int:
        return x, y
    return None


def _same_manual_owner(old: dict[str, Any], new: dict[str, Any]) -> bool:
    # Quantized candidate IDs are not physical identity. Require the same
    # marker/variant and an unchanged, nonempty engine observation. Never
    # compare the manually corrected output word to the raw OCR lemma.
    if (
        type(old.get("column")) is not int
        or type(new.get("column")) is not int
        or old["column"] != new["column"]
        or old.get("position_variant", "refined") != new.get("position_variant", "refined")
        or _source_xy(old) is None
        or _source_xy(old) != _source_xy(new)
    ):
        return False
    for engine in ("paddle", "tesseract", "lens"):
        before, after = old.get(engine), new.get(engine)
        if not isinstance(before, dict) or not isinstance(after, dict):
            continue
        xy = _source_xy(before)
        lemma = before.get("lemma")
        if (xy is not None and xy == _source_xy(after)
                and isinstance(lemma, str) and lemma.strip()
                and lemma == after.get("lemma")):
            return True
    return False


@dataclass(frozen=True)
class ManualReplaySource:
    manual_path: Path
    manual_bytes: bytes | None
    cache_path: Path
    prior_cache_bytes: bytes | None = None

    def verify(self) -> None:
        if _read_optional_bytes(self.manual_path) != self.manual_bytes:
            raise _manual_replay_error("人工选择来源在识别期间发生变化")
        if self.prior_cache_bytes is not None and _read_optional_bytes(self.cache_path) != self.prior_cache_bytes:
            raise _manual_replay_error("旧OCR候选来源在识别期间发生变化")


def preflight_manual_replay(
    cache_path: Path | None, review_candidates: list[dict[str, Any]],
    overrides: dict[str, dict[str, Any]],
) -> ManualReplaySource | None:
    """Protect human decisions at the OCR publication boundary.

    Keep the legacy read-only adapter's soft-miss behavior for callers that
    only display diagnostics, but do not authorize a replacement page from
    an invalid or ambiguous manual sidecar. No ID guessing or migration.
    """
    if cache_path is None:
        return None
    path = cache_path.with_name(f"{cache_path.stem}_manual_selection.json")
    raw = _read_optional_bytes(path)
    if raw is None:
        if overrides:
            raise _manual_replay_error("人工选择来源缺失")
        return ManualReplaySource(path, None, cache_path)
    from ..proofreading.candidate_delete import _load_unambiguous_json
    try:
        document = _load_unambiguous_json(raw)
        if (
            not isinstance(document, dict)
            or type(document.get("version", 1)) is not int
            or document.get("version", 1) != 1
            or ("page" in document and document["page"] != cache_path.stem)
            or not isinstance(document.get("overrides"), dict)
        ):
            raise ValueError("invalid manual selection schema")
        owned = document["overrides"]
        for cid, value in owned.items():
            if (not cid or not isinstance(value, dict) or not value
                    or set(value) - {"selected", "word", "engine"}
                    or ("selected" in value and type(value["selected"]) is not bool)
                    or ("word" in value and value["word"] is not None and not isinstance(value["word"], str))
                    or ("engine" in value and value["engine"] is not None and not isinstance(value["engine"], str))):
                raise ValueError("invalid manual override record")
        if owned != overrides:
            raise ValueError("manual selection changed or cannot be read consistently")
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise _manual_replay_error("人工选择格式或页归属不可信") from exc
    if not owned:
        return ManualReplaySource(path, raw, cache_path)

    prior_raw = _read_optional_bytes(cache_path)
    if prior_raw is None:
        raise _manual_replay_error("缺少旧OCR候选，无法证明人工决定归属")
    try:
        prior = _load_unambiguous_json(prior_raw)
        if not isinstance(prior, dict) or not isinstance(prior.get("review_candidates"), list):
            raise ValueError("missing candidate inventory")
        previous = _candidate_index(prior["review_candidates"])
    except (ValueError, TypeError, UnicodeError, RecursionError) as exc:
        raise _manual_replay_error("旧OCR候选来源不可信") from exc
    current = _candidate_index(review_candidates)
    for cid in owned:
        before, after = previous.get(cid, []), current.get(cid, [])
        if len(before) != 1 or len(after) != 1:
            raise _manual_replay_error(f"候选 {cid} 缺失或归属不唯一")
        if not _same_manual_owner(before[0], after[0]):
            raise _manual_replay_error(f"候选 {cid} 物理位置或原始OCR证据已变化")
    source = ManualReplaySource(path, raw, cache_path, prior_raw)
    source.verify()
    return source


def apply_manual_selection_overrides(
    review_candidates: list[dict[str, Any]], overrides: dict[str, dict[str, Any]],
) -> None:
    # Validate before the first mutation; one human decision cannot own two
    # rows with the same quantized ID.
    index = _candidate_index(review_candidates)
    for cid in overrides:
        if len(index.get(cid, [])) > 1:
            raise _manual_replay_error(f"候选 {cid} 归属不唯一")
    for item in review_candidates:
        override = overrides.get(str(item.get("candidate_id", "")))
        if not override:
            continue
        if "selected" in override:
            item["selected"] = bool(override["selected"])
        if override.get("word") is not None:
            item["word"] = str(override.get("word") or "")
        if override.get("engine"):
            item["final_engine"] = str(override["engine"])
        item["manual_override"] = True
        item["decision_reason"] = "manual_override"
        issues = list(item.get("issue_types", []) or [])
        if "MANUAL_OVERRIDE" not in issues:
            issues.append("MANUAL_OVERRIDE")
        item["issue_types"] = issues

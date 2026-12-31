"""PC-Bench pilot: strict provenance and geometry-first text scoring.

Local, read-only evaluation and a trusted detector callback adapter.
Synthetic contracts and human-reviewed scans are never pooled.
"""
from __future__ import annotations

from collections import defaultdict
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import re
from statistics import median

from .detection_quality_metrics import match_sorted_marker_rows, pooled_counts

MANIFEST_SCHEMA = "pc-bench-manifest-v1"
TRUTH_SCHEMA = "pc-bench-page-truth-v1"
PREDICTION_SCHEMA = "pc-bench-predictions-v1"
REPORT_SCHEMA = "pc-bench-evaluation-v1"
_DIGEST = re.compile(r"[0-9a-f]{64}")
_REVISION = re.compile(r"[0-9a-f]{40}|[0-9a-f]{64}")


def _string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a nonempty string")
    return value


def _digest(value, label):
    if not isinstance(value, str) or _DIGEST.fullmatch(value) is None:
        raise ValueError(f"{label} must be a lowercase SHA-256")
    return value


def _records(value, label):
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError(f"{label} must be a list of objects")
    return value


def _load_json(data):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError("Duplicate JSON key")
            result[key] = value
        return result
    result = json.loads(data, object_pairs_hook=unique)
    if not isinstance(result, dict):
        raise ValueError("Expected a JSON object")
    return result


def _local_file(root, name):
    path = (root / _string(name, "relative file")).resolve()
    if Path(name).is_absolute() or not path.is_relative_to(root) or not path.is_file():
        raise ValueError("Benchmark file must be inside the manifest directory")
    return path


def _file_digest(path):
    with path.open("rb") as stream:
        return sha256_stream(stream)


def sha256_stream(stream):
    digest = sha256()
    for block in iter(lambda: stream.read(1024 * 1024), b""):
        digest.update(block)
    return digest.hexdigest()


def _entry_rows(value, *, truth=False):
    rows = []
    for item in _records(value, "entries"):
        column, v, word = item.get("column"), item.get("v"), item.get("text")
        if (type(column) is not int or type(v) is not int or min(column, v) < 0
                or not isinstance(word, str) or (truth and not word)):
            raise ValueError("Entries require nonnegative integer column/v and text")
        # Reject lone surrogates from JSON escapes; preserve all valid Unicode.
        word.encode("utf-8")
        rows.append((column, v, word))
    return sorted(rows, key=lambda row: row[:2])


def edit_distance(left, right):
    """Levenshtein distance over Unicode code points; no silent normalization."""
    if len(left) < len(right):
        left, right = right, left
    prior = list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        row = [i]
        for j, b in enumerate(right, 1):
            row.append(min(row[-1] + 1, prior[j] + 1, prior[j - 1] + (a != b)))
        prior = row
    return prior[-1]


def page_counts(predictions, truth, tolerance, *, _reference_offsets=None):
    """Match geometry only, then quantify exact text, edits and missed words."""
    if type(tolerance) is not int or tolerance < 0:
        raise ValueError("tolerance must be a nonnegative integer")
    pred = _entry_rows(predictions)
    ref = _entry_rows(truth, truth=True)
    pairs = match_sorted_marker_rows([r[:2] for r in pred], [r[:2] for r in ref], tolerance)
    pi, ri = {p for p, _ in pairs}, {r for _, r in pairs}
    if _reference_offsets is not None:
        # Same immutable truth sequence for both runs. None means missed;
        # zero is a genuine exact-position match. Never include text or XY.
        offsets = [None] * len(ref)
        for p, r in pairs:
            offsets[r] = abs(pred[p][1] - ref[r][1])
        _reference_offsets.extend(offsets)
    edits = sum(edit_distance(pred[p][2], ref[r][2]) for p, r in pairs)
    missed_chars = sum(len(row[2]) for i, row in enumerate(ref) if i not in ri)
    extra_chars = sum(len(row[2]) for i, row in enumerate(pred) if i not in pi)
    return {
        "tp": len(pairs), "fp": len(pred) - len(pairs), "fn": len(ref) - len(pairs),
        "exact_text": sum(pred[p][2] == ref[r][2] for p, r in pairs),
        "matched_edits": edits, "matched_reference_chars": sum(len(ref[r][2]) for _, r in pairs),
        "end_to_end_edits": edits + missed_chars + extra_chars,
        "reference_chars": sum(len(row[2]) for row in ref),
        "position_offsets": [abs(pred[p][1] - ref[r][1]) for p, r in pairs],
    }


def _summarize(rows, *, geometry_only=False):
    keys = ("tp", "fp", "fn", "exact_text", "matched_edits", "matched_reference_chars",
            "end_to_end_edits", "reference_chars", "failed_pages")
    counts = {key: sum(row[key] for row in rows) for key in keys}
    offsets = sorted(offset for row in rows for offset in row["position_offsets"])

    def ratio(a, b):
        return round(a / b, 6) if b else None
    summary = {
        "pages": len(rows), **counts,
        **pooled_counts(counts["tp"], counts["fp"], counts["fn"]),
        "matched_exact_rate": ratio(counts["exact_text"], counts["tp"]),
        "all_reference_exact_rate": ratio(counts["exact_text"], counts["tp"] + counts["fn"]),
        "all_prediction_exact_rate": ratio(counts["exact_text"], counts["tp"] + counts["fp"]),
        "median_abs_delta_v": median(offsets) if offsets else None,
        "p95_abs_delta_v": offsets[ceil(len(offsets) * .95) - 1] if offsets else None,
        "matched_cer": ratio(counts["matched_edits"], counts["matched_reference_chars"]),
        "end_to_end_cer": ratio(counts["end_to_end_edits"], counts["reference_chars"]),
    }
    if geometry_only:
        for key in ("exact_text", "matched_edits", "matched_reference_chars", "end_to_end_edits",
                    "matched_exact_rate", "all_reference_exact_rate", "all_prediction_exact_rate",
                    "matched_cer", "end_to_end_cer"):
            summary[key] = None
    return summary


def _manifest_selection(manifest, split):
    if split not in {"train", "development", "test"}:
        raise ValueError("unknown split")
    if manifest.get("schema") != MANIFEST_SCHEMA:
        raise ValueError("Unknown PC-Bench schema")
    _string(manifest.get("version"), "dataset version")
    if manifest.get("dataset_kind") not in {"synthetic_contract", "human_verified_scan"}:
        raise ValueError("Unknown dataset evidence class")
    books, seen_sources, expected = {}, set(), {}
    for book in _records(manifest.get("dictionaries"), "dictionaries"):
        bid = _string(book.get("id"), "dictionary id")
        if bid in books or book.get("split") not in {"train", "development", "test"}:
            raise ValueError("Duplicate dictionary or invalid split")
        for field in ("license", "provenance", "language", "layout"):
            _string(book.get(field), field)
        books[bid] = book
        ids = set()
        pages = _records(book.get("pages"), "pages")
        if not pages:
            raise ValueError("Dictionary must contain pages")
        for page in pages:
            pid = _string(page.get("id"), "page id")
            source = _digest(page.get("source_sha256"), "source digest")
            _digest(page.get("truth_sha256"), "truth digest")
            if pid in ids or source in seen_sources:
                raise ValueError("Duplicate page id or source digest across dataset")
            ids.add(pid)
            seen_sources.add(source)
            if book["split"] == split:
                expected[(bid, pid)] = page
    if not expected:
        raise ValueError("Selected split is empty")
    return books, expected


def _prediction_scope(value):
    if value not in ("geometry_and_text", "geometry_only"):
        raise ValueError("Unknown prediction scope")
    return value


def produce_predictions(manifest_path, *, split, revision, config_sha256, model_sha256, detect,
                        prediction_scope="geometry_and_text"):
    """Run a trusted local detector on exact source bytes, without opening truth.

    The callable receives only immutable scan bytes and book/page identifiers;
    no truth records, project state or source filesystem path. Source/provenance
    faults abort the run; inference failures are explicit failed pages. The
    callable is trusted code, not sandboxed or prevented from network access.
    Return a prediction document without writing anything to disk.
    """
    if not isinstance(revision, str) or _REVISION.fullmatch(revision) is None:
        raise ValueError("Predictions require an exact revision")
    _digest(config_sha256, "config digest")
    _digest(model_sha256, "model digest")
    scope = _prediction_scope(prediction_scope)
    path = Path(manifest_path).resolve()
    manifest_data = path.read_bytes()
    manifest = _load_json(manifest_data)
    _, expected = _manifest_selection(manifest, split)
    # Verify every selected source before any detector invocation. Each scan
    # is rechecked against the same digest when reading its actual input.
    for page in expected.values():
        if _file_digest(_local_file(path.parent, page.get("source_file"))) != page["source_sha256"]:
            raise ValueError("Source digest mismatch")
    pages = []
    for (bid, pid), page in expected.items():
        source = page["source_sha256"]
        data = _local_file(path.parent, page.get("source_file")).read_bytes()
        if sha256(data).hexdigest() != source:
            raise ValueError("Source digest mismatch")
        try:
            entries = detect(data, bid, pid)
        except Exception:
            # Do not include exception text, which can contain OCR text or paths.
            status, entries = "failed", []
        else:
            # Bad adapter output is a contract error, not a legitimate failed page.
            entries = [dict(column=col, v=v, text=text) for col, v, text in _entry_rows(entries)]
            if scope == "geometry_only" and any(row["text"] for row in entries):
                raise ValueError("Geometry-only predictions cannot contain recognized text")
            status = "ok"
        finally:
            del data
        if _file_digest(_local_file(path.parent, page.get("source_file"))) != source:
            raise ValueError("Source changed during prediction")
        pages.append(dict(dictionary_id=bid, page_id=pid, source_sha256=source,
                          coordinate_space="canonical_column_v", status=status, entries=entries))
    if path.read_bytes() != manifest_data:
        raise ValueError("Manifest changed during prediction")
    return dict(schema=PREDICTION_SCHEMA, manifest_sha256=sha256(manifest_data).hexdigest(),
                revision=revision, config_sha256=config_sha256, model_sha256=model_sha256,
                pages=pages, **({"prediction_scope": scope} if scope == "geometry_only" else {}))


def evaluate(manifest_path, predictions_path, *, split="test", tolerance=12, page_details=False,
             _alignment_by_page=None):
    """Verify source/truth hashes, complete split coverage, then score each book.

    No OCR execution, dataset transfer, write-back, text or path in report.
    Explicit failed pages count all references as missed, not excluded.
    """
    if split not in {"train", "development", "test"}:
        raise ValueError("unknown split")
    if type(tolerance) is not int or tolerance < 0:
        raise ValueError("tolerance must be a nonnegative integer")
    manifest_path = Path(manifest_path).resolve()
    manifest_data = manifest_path.read_bytes()
    run_data = Path(predictions_path).read_bytes()
    manifest, run = _load_json(manifest_data), _load_json(run_data)
    if manifest.get("schema") != MANIFEST_SCHEMA or run.get("schema") != PREDICTION_SCHEMA:
        raise ValueError("Unknown PC-Bench schema")
    version = _string(manifest.get("version"), "dataset version")
    kind = manifest.get("dataset_kind")
    if kind not in {"synthetic_contract", "human_verified_scan"}:
        raise ValueError("Unknown dataset evidence class")
    if run.get("manifest_sha256") != sha256(manifest_data).hexdigest():
        raise ValueError("Prediction manifest digest mismatch")
    revision = run.get("revision")
    if not isinstance(revision, str) or _REVISION.fullmatch(revision) is None:
        raise ValueError("Predictions require an exact revision")
    config = _digest(run.get("config_sha256"), "config digest")
    model = _digest(run.get("model_sha256"), "model digest")
    scope = _prediction_scope(run.get("prediction_scope", "geometry_and_text"))
    geometry_only = scope == "geometry_only"
    books, expected = _manifest_selection(manifest, split)
    supplied = {}
    for page in _records(run.get("pages"), "prediction pages"):
        key = (_string(page.get("dictionary_id"), "dictionary id"), _string(page.get("page_id"), "page id"))
        if key in supplied or key not in expected:
            raise ValueError("Duplicate or out-of-split prediction page")
        supplied[key] = page
    if supplied.keys() != expected.keys():
        raise ValueError("Incomplete prediction coverage; use explicit failed page records")
    results = defaultdict(list)
    pages = []
    root = manifest_path.parent
    for (bid, pid), page in expected.items():
        source = page["source_sha256"]
        if _file_digest(_local_file(root, page.get("source_file"))) != source:
            raise ValueError("Source digest mismatch")
        truth_data = _local_file(root, page.get("truth_file")).read_bytes()
        if sha256(truth_data).hexdigest() != page["truth_sha256"]:
            raise ValueError("Truth digest mismatch")
        truth = _load_json(truth_data)
        required_label = "human_verified" if kind == "human_verified_scan" else "synthetic_contract"
        if (truth.get("schema") != TRUTH_SCHEMA or truth.get("source_sha256") != source
                or truth.get("annotation_status") != required_label
                or truth.get("coordinate_space") != "canonical_column_v"):
            raise ValueError("Truth provenance or coordinate contract mismatch")
        prediction = supplied[(bid, pid)]
        if (prediction.get("source_sha256") != source
                or prediction.get("coordinate_space") != "canonical_column_v"
                or prediction.get("status") not in {"ok", "failed"}):
            raise ValueError("Prediction provenance or coordinate contract mismatch")
        failed = prediction["status"] == "failed"
        if failed and prediction.get("entries") != []:
            raise ValueError("Failed page must explicitly contain an empty entries list")
        if geometry_only and any(text for _, _, text in _entry_rows(prediction.get("entries"))):
            raise ValueError("Geometry-only predictions cannot contain recognized text")
        offsets = [] if _alignment_by_page is not None else None
        row = page_counts(prediction.get("entries"), truth.get("entries"), tolerance,
                          _reference_offsets=offsets)
        if _alignment_by_page is not None:
            _alignment_by_page[(bid, pid)] = offsets
        row["failed_pages"] = int(failed)
        results[bid].append(row)
        if page_details:
            pages.append({"dictionary_id": bid, "page_id": pid, **_summarize([row], geometry_only=geometry_only)})
    by_language, by_layout = defaultdict(list), defaultdict(list)
    for bid, rows in results.items():
        by_language[books[bid]["language"]].extend(rows)
        by_layout[books[bid]["layout"]].extend(rows)
    return {
        "schema": REPORT_SCHEMA, "dataset_version": version, "dataset_kind": kind,
        "manifest_sha256": sha256(manifest_data).hexdigest(),
        "predictions_sha256": sha256(run_data).hexdigest(),
        "revision": revision, "config_sha256": config, "model_sha256": model,
        "split": split, "tolerance": tolerance,
        "text_unit": None if geometry_only else "unicode_code_point_without_normalization",
        **({"prediction_scope": scope} if geometry_only else {}),
        "per_dictionary": {bid: _summarize(rows, geometry_only=geometry_only) for bid, rows in sorted(results.items())},
        "per_language": {key: _summarize(rows, geometry_only=geometry_only) for key, rows in sorted(by_language.items())},
        "per_layout": {key: _summarize(rows, geometry_only=geometry_only) for key, rows in sorted(by_layout.items())},
        "pooled": _summarize([row for rows in results.values() for row in rows], geometry_only=geometry_only),
        **({"per_page": pages} if page_details else {}),
        "limitation": "Provenance fields are declared by the dataset owner; synthetic results are not real-scan accuracy.",
    }


_COMPARISON_KEYS = (
    "tp", "fp", "fn", "exact_text", "failed_pages", "precision", "recall", "f1",
    "matched_exact_rate", "all_reference_exact_rate", "all_prediction_exact_rate",
    "matched_cer", "end_to_end_cer", "median_abs_delta_v", "p95_abs_delta_v",
    "end_to_end_edits",
)


def _score_delta(before, after):
    """Candidate minus baseline; undefined rates remain undefined."""
    return {
        key: (round(after[key] - before[key], 6)
              if before[key] is not None and after[key] is not None else None)
        for key in _COMPARISON_KEYS
    }


_REFERENCE_TRANSITION_KEYS = (
    "matched_both", "missed_both", "newly_matched", "newly_missed",
    "position_improved", "position_worsened", "position_unchanged",
)


def _reference_transitions(before, after):
    """Compare the same ordered reference indices, not prediction identities.

    Each entry is an absolute V error or None for a missed reference.
    The matching algorithm and tie-break remain unchanged. Only references
    matched by BOTH runs can contribute to positional change.
    """
    if len(before) != len(after):
        raise ValueError("Comparison reference coverage changed")
    counts = dict.fromkeys(_REFERENCE_TRANSITION_KEYS, 0)
    for a, b in zip(before, after, strict=True):
        if a is None:
            counts["missed_both" if b is None else "newly_matched"] += 1
        elif b is None:
            counts["newly_missed"] += 1
        else:
            counts["matched_both"] += 1
            key = ("position_improved" if b < a else
                   "position_worsened" if b > a else "position_unchanged")
            counts[key] += 1
    return counts


def _summarize_reference_transitions(rows):
    """Pool per-page transition counts without concealing a regressed book."""
    by_book = {}
    for row in rows:
        book = by_book.setdefault(row["dictionary_id"], {
            "reference_transitions": dict.fromkeys(_REFERENCE_TRANSITION_KEYS, 0),
            "pages_with_regression_signals": 0,
            "pages_with_newly_missed_references": 0,
            "pages_with_position_worsening": 0,
        })
        transitions = row["reference_transitions"]
        for name in _REFERENCE_TRANSITION_KEYS:
            book["reference_transitions"][name] += transitions[name]
        book["pages_with_regression_signals"] += bool(row["regression_signals"])
        book["pages_with_newly_missed_references"] += bool(transitions["newly_missed"])
        book["pages_with_position_worsening"] += bool(transitions["position_worsened"])
    return dict(sorted(by_book.items()))


def compare_runs(manifest_path, baseline_path, candidate_path, *, split="test", tolerance=12):
    """Paired full-coverage comparison without hiding failed or regressed pages."""
    baseline_offsets, candidate_offsets = {}, {}
    baseline = evaluate(manifest_path, baseline_path, split=split, tolerance=tolerance,
                        page_details=True, _alignment_by_page=baseline_offsets)
    candidate = evaluate(manifest_path, candidate_path, split=split, tolerance=tolerance,
                         page_details=True, _alignment_by_page=candidate_offsets)
    for key in ("manifest_sha256", "dataset_kind", "dataset_version", "split", "tolerance", "text_unit"):
        if baseline[key] != candidate[key]:
            raise ValueError("Comparison requires the same frozen dataset and scoring contract")
    if baseline.get("prediction_scope") != candidate.get("prediction_scope"):
        raise ValueError("Comparison requires the same prediction scope")
    def page_map(report):
        return {(row["dictionary_id"], row["page_id"]): row for row in report.pop("per_page")}
    before, after = page_map(baseline), page_map(candidate)
    if not (before.keys() == after.keys() == baseline_offsets.keys() == candidate_offsets.keys()):
        raise ValueError("Comparison page coverage changed")
    rows = []
    pooled_transitions = dict.fromkeys(_REFERENCE_TRANSITION_KEYS, 0)
    newly_failed = recovered = 0
    for key in sorted(before):
        a, b = before[key], after[key]
        if (a["tp"] + a["fn"], a["reference_chars"]) != (b["tp"] + b["fn"], b["reference_chars"]):
            raise ValueError("Comparison reference counts changed")
        delta = _score_delta(a, b)
        newly_failed += int(not a["failed_pages"] and bool(b["failed_pages"]))
        recovered += int(bool(a["failed_pages"]) and not b["failed_pages"])
        worse = [metric for metric in ("fp", "fn", "end_to_end_edits", "failed_pages")
                 if delta[metric] is not None and delta[metric] > 0]
        if delta["exact_text"] is not None and delta["exact_text"] < 0:
            worse.append("exact_text")
        transitions = _reference_transitions(baseline_offsets[key], candidate_offsets[key])
        for name, count in transitions.items():
            pooled_transitions[name] += count
        # Report losses hidden by a net improvement or equal FN count.
        # Ordinary increased FN is already a regression signal.
        if transitions["newly_missed"] and delta["fn"] <= 0:
            worse.append("newly_missed_reference")
        if transitions["position_worsened"]:
            worse.append("matched_reference_position_worsened")
        rows.append({"dictionary_id": key[0], "page_id": key[1], "delta": delta,
                     "reference_transitions": transitions, "regression_signals": worse})
    strata = {}
    for name in ("per_dictionary", "per_language", "per_layout"):
        if baseline[name].keys() != candidate[name].keys():
            raise ValueError("Comparison strata changed")
        strata[name] = {key: _score_delta(baseline[name][key], candidate[name][key])
                        for key in baseline[name]}
    return {
        "schema": "pc-bench-comparison-v1",
        "baseline": baseline, "candidate": candidate,
        "delta": {"pooled": _score_delta(baseline["pooled"], candidate["pooled"]), **strata},
        "per_page": rows,
        "reference_transitions": pooled_transitions,
        "reference_transitions_by_dictionary": _summarize_reference_transitions(rows),
        "pages_with_regression_signals": sum(bool(row["regression_signals"]) for row in rows),
        "newly_failed_pages": newly_failed, "recovered_pages": recovered,
        "limitation": "Paired descriptive deltas and reference-index transitions under the deterministic geometry matcher, "
                      "not statistical significance or persistent prediction identity. "
                      "Position changes use only references matched in both runs. "
                      "Different declared configs/models may confound revision effects. "
                      "Use anonymized page identifiers before sharing.",
    }

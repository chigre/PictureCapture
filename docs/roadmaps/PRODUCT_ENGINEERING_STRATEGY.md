# Picture Capture — owner-approved product and engineering strategy

Approved by the project owner on 2026-12-26. This is the durable strategic
reference across conversations and development agents. The live execution
entry remains [CORE_QUALITY_RESUME.md](CORE_QUALITY_RESUME.md); actual Git
history, exact-head CI and issue handoffs determine delivery state. This
document is not a round-by-round progress log.

## Product mission and decision rule

Become a leading specialized **Dictionary Digitization and Lexicographic
Production Workstation** for scanned dictionaries, dictionaries of historical
languages and complex lexicographic documents. Optimize the complete
scan-to-verified-deliverable workflow, not generic OCR leaderboard scores.
Differentiate through local-first processing, dictionary-aware page and
headword structure, precise marker/crop geometry, efficient human review,
and compatibility with historical PDIC/PicDic workflows.

The north-star outcome is **quality-accepted entries per human working hour**,
including correction, missed entries, verification and export. Pair it with
headword/geometry accuracy, responsiveness, resource use and recoverability.
Do not maximize commit counts, feature counts, test counts or CPU utilization
as substitutes. Treat ABBYY FineReader, Transkribus, eScriptorium,
GROBID-Dictionaries, Elexifier, Lexonomy and PaddleOCR as capability reference
points, not as proven inferior competitors. No industry-leading claim before
controlled comparable real-dictionary evidence.

## Ten engineering programs

| ID | Program | Scope and evidence of completion |
| --- | --- | --- |
| ARC | Modular architecture | Incremental modular monolith; explicit Project/Page/Entry/Profile identity and application commands; separate view, domain and disk states; one owner per operation; remove redundant compatibility execution only after verified parity. |
| PERF | Interactive responsiveness | Profile process launch/imports, construction, restored project/page, first marker, first accepted native proofreading input; foreground-first rendering, bounded caches and incremental indexes; measure median/P95/P99 and exact output parity. |
| EXEC | Multicore and scheduling | Consolidate existing worker owners, prioritize foreground, bound CPU/process/I/O/GPU resources, avoid nested native threads, cancel stale results, pause/resume safe batches, measure throughput and peak main/child RSS. Hardware GPU acceptance remains deferred until real hardware. |
| DATA | Reliability | Coordinate Settings/Profile and page sidecars, atomic publication, durable intent/recovery where needed, external conflict detection, verified backups, recovery/diagnostics, undo/redo. Preserve originals, confirmed human input and historical formats. SQLite only as a reversible auxiliary-index/journal pilot until an explicit migration decision. |
| OCR | Dictionary-specific recognition | Measure headword detection separately from OCR text; multilingual/vertical/rare characters, layout/reading order, boundary/crop completeness, explainable calibrated evidence fusion, local selective secondary OCR. Model/VLM experiments opt-in and benchmark-driven; no silent human override or private scan upload. |
| PROF | Adaptive Profile | Representative-page diversity, validated template/version reuse, detect mixed layout, propose changes with evidence, validate before broad application. First solve settings/profile consistency and recovery. |
| REV | Human review productivity | Whole-project risk-ranked queue, missed/duplicate/incorrect geometry, native keyboard/IME, source/crop/evidence linkage, review confirmation and reversible batch actions, sampling of accepted high-confidence output. |
| UX | Professional interaction | Task/project/quality views, keyboard-first workflows, focus and state continuity, accessible/high-DPI and multilingual typography; no framework rewrite by default. Evaluate independent Qt prototype only against measured benefit and migration cost. |
| IO | Interoperability | Keep PDIC/PPP/PicDic and crop contracts; PDF input, JSON/CSV, PAGE/ALTO, TEI Lex-0 only with semantic fidelity, IIIF, CLI and SDK/plugin experiments with explicit boundaries. |
| QA | Evidence and delivery | PC-Bench, fault injection, real three-platform GUI/wheel/IME checks, exact-head risk gates, CPU endurance, dependency/security review, reproducible signed releases/SBOM, safe install/rollback, privacy-preserving diagnostics. |

Suggested effort mix over a rolling milestone: PERF+EXEC 25%, OCR 20%,
REV+UX 20%, ARC+DATA 15%, QA 10%, PROF+IO/other ecosystem 10% (assign
cross-cutting work once). Safety, release blockers and owner directions
override the mix. Avoid endless local repairs and unmeasured rewrites.

## PC-Bench and acceptance

Use public-domain/licensed or explicitly authorized real scans; record
provenance/license, language/script, layout/quality, annotation protocol,
version and source hashes. Keep originals immutable. Separate train,
development and locked evaluation by **dictionary**, not adjacent page.
Start with a small independently checked pilot, then aim for 20–30 books
and 1,000+ annotated pages covering modern/historical, CJK/Latin, bilingual,
vertical, mixed columns, illustrations, wrap/continuation, Unicode and rare
characters. Report per-book and per-stratum results, not just pooled totals.
Use synthetic fixtures for invariants/faults/scale, not recognition claims.

Measure headword detection precision/recall/F1 with explicit page-local
one-to-one geometry matching and tolerance; exact word match and CER
(separate missed/spurious entries and matched-only accuracy); marker
coordinate errors, reading order, crop completeness, reviewer correction
time and final independently verified yield. Record CPU/GPU, RAM, OS, exact
revision, dataset/config/model hashes, run counts, median/P95/P99 and peak
RSS; repeat comparable workloads. Never weaken parity or exclude failures
to improve reported speed. Treat target values as proposals, not results.

| Metric | Next milestone target | Longer-term challenge |
| --- | --- | --- |
| Same synthetic startup-to-first-accepted-input | <=1 s | <=0.7 s |
| Cached navigation P95 | <=150 ms | <=80 ms |
| Ordinary interaction P95 | <=50 ms | <=30 ms |
| Headword localization F1 on defined benchmark | >=97% | >=99% |
| Clear modern-print exact headword text | >=95% | >=98% |
| Human correction time at equal verified quality | -30% | -50–70% |
| 8-core CPU batch speedup vs comparable serial | >=2x | >=4x |
| Tested project scale | 5,000 pages | 10,000+ |
| Extended production run | 8 h | 24 h |
| Confirmed data loss in defined fault matrix | 0 | 0 |
| Unaddressed major release security findings | 0 | 0 |

Existing mandatory two-hour endurance and risk gates remain unchanged; 8/24 h
are additional milestone targets, not a replacement. Recalibrate targets
against real hardware and benchmark strata, never claim achieved values
without evidence.

## Milestones (provisional version labels; no automatic version bump)

1. **v2.15 — production stability and speed**: converge the current large
   draft, fix security and recovery blockers, profile startup/session and
   UI hot paths, validate bounded multicore execution, exact-head full
   regression and installed-wheel endurance, release decision by owner.
2. **v2.16 — recognition and human productivity**: PC-Bench pilot and
   held-out evaluations, OCR/profile evidence, risk-based review queue and
   measured human-time savings.
3. **v2.17 — professional workstation**: scalable project/quality/task
   views, durable history, advanced UX, format interoperability and CLI.
4. **v3.0 — mature platform**: unify domain contracts and tested adaptive
   workflows, stable extension interfaces and production ecosystem. Not a
   rewrite mandate or a commitment to any new GUI framework.

Run parallel small, reviewable work slices in the existing draft; do not
block all benchmark work on perfect architecture. A milestone must have a
clear user outcome, baseline, acceptance criteria, regressions and a
reversible delivery path.

## Cross-session execution contract

At every new development conversation: read this strategy via AGENTS and
the live resume entry, verify actual main/active draft HEAD and exact-head
CI, inspect current issue handoffs (#541 performance, #671 settings),
respect active jobs and stale-candidate protection. Select a cohesive
high-impact batch mapped to program IDs; prioritize launch-to-actionable
and production blockers, then broaden to measured OCR/review productivity.
Do actual implementation and verification rather than repeatedly restating
plans. Record exact commits, checks run/not run, limitations, and next
specific task in issue handoff. Do not create duplicate round logs.

Owner constraints: no Codex; retain one active draft PR (#669 as of
approval), no force push or main merge without explicit owner direction;
never weaken tests/risk/security gates, change schemas without explicit
migration approval, upload private project/training data, or claim
performance/hardware/real-user acceptance from synthetic or isolated tests.
Use expected-head fast-forward after reviewing current CI and exact parent.
Distinguish published code from unpublished Git objects and local
verification from full repository/production acceptance.

## First executable backlog

- PERF: retain fixed and direct startup comparison; examine session restore,
  application imports and window construction with measured phase evidence.
- EXEC: inspect existing worker pools and resource ownership; pilot bounded
  CPU scheduling on proven independent pages with serial parity.
- DATA: converge current optional writers, then plan recoverable Profile
  pair transaction and close/switch coordination instead of per-widget
  fences indefinitely.
- QA: make PC-Bench manifest/metric definitions and small lawful pilot;
  independently audit lock candidate, preserve final release gates.
- OCR/REV: benchmark current headword/layout pipelines; use error strata to
  select next recognition improvement and review prioritization.
- PROF/UX/IO: preserve existing workflows; design validated profile reuse,
  keyboard productivity, interoperable formats when prerequisites pass.

Change strategy only on owner direction or documented evidence-based
proposal. Keep live task selection and handoffs separate from this file.

# P1 production endurance and GPU hardware acceptance

These are separate from the existing three-platform regression gate; do not
report P1 hardware acceptance on a simulated device or after a short run.

## Acceptance scope and current status

- Three-platform synthetic production acceptance (128 high-resolution pages,
  1,024 exported images, 1,000 indexed pages, 3,000 index markers, and 32
  distinct native OCR results): passed at `d2795c7`. See CI run
  [48848792425](https://github.com/chigre/PictureCapture/actions/runs/48848792425)
  for installed-wheel job logs. The final compatibility gate is tracked
  independently of these individual production results.
- Two-hour CPU/Tesseract production endurance: first passed at `4a9f94f`
  ([run 49005500545](https://github.com/chigre/PictureCapture/actions/runs/49005500545/job/150731999908)).
  The installed-wheel Linux process completed 111 cycles in 7,249.14
  seconds: 23,199 navigations, 113,664 verified crop images and 3,552
  exact OCR texts. Sustained RSS growth was 73,224,192 bytes versus the
  unchanged 134,217,728-byte budget. This is revision-specific CPU
  acceptance; newer revisions must pass their own gate.
  The first complete run at `02c7575` failed the settled-RSS gate, despite
  completing 96 cycles in 7,216.546 seconds. See
  [run 48958266786](https://github.com/chigre/PictureCapture/actions/runs/48958266786/job/150581248948).
  Observed sustained growth: 1,820,487,680 bytes versus a 134,217,728-byte
  budget. This is historical revision-specific evidence, not the result
  of the current branch. Ordinary smoke is not a substitute for a new
  complete passing run.
- NVIDIA GPU hardware acceptance: explicitly deferred at the owner's request.
  Preserve the test script and evidence criteria for later local Windows
  execution. It is not a blocker for current CPU-focused development or
  acceptance. Do not report GPU validation or speedup before obtaining the
  actual hardware evidence.

## Two-hour production endurance

The Production endurance Actions workflow runs the installed wheel in one
persistent Tk process for at least 120 minutes and eight complete cycles.
Each cycle opens a 12-page high-resolution project, a 128-page / 1,024-marker
project (including parallel PNG publication and pixel checks), a 1,000-page
index, and a 16-page native OCR project. It returns to the control project
and checks source hashes, persisted text, settled GUI ownership and no
orphan crop workers. Synthetic cycle directories are removed after switch.
The test verifies settled RSS against an explicit tolerance (larger of
128 MiB and 25% of the median after warm-up). This is a practical leak
screen, not proof of zero leaks. RSS is the main process only; crop child
peaks are not included. Missing, zero or invalid RSS samples fail the
acceptance rather than being silently treated as low memory use. The job
prints the active cycle and phase before each major operation, and flushes
each completed cycle's metrics to the log. Preserve the complete log and
final JSON, including failed or interrupted attempts.

### Development cadence and milestone acceptance

Ordinary Draft PR pushes use regular CI and short diagnostics, not a new
two-hour run on every synchronization. During active development, select
a stable checkpoint approximately daily and after significant changes to
memory ownership, threading, caching or image processing. Request a full
run by adding the `production-endurance` PR label (remove and re-add it
for a later checkpoint), or by using workflow dispatch when available.
A persistent label does not retrigger the long job on Draft pushes.
Ready-for-review and subsequent non-Draft synchronizations automatically
execute the complete long workload. Previously started runs are preserved.

A skipped job, successful wrapper workflow with a skipped job, or result
from a different head is **not** endurance acceptance. Before merging or
releasing, verify that the actual `linux-production-120-minutes` job ran
successfully on the final candidate, with the complete log and final JSON;
record the PR head and checked-out revision. If the head changes, repeat
the final acceptance. A skipped check must never be treated as satisfying
this release policy. Existing duration, workload, RSS gate, logs and
platform-specific acceptance requirements remain unchanged.

## Reproduce saved-session startup and first-edit latency

Use the opt-in `scripts/benchmark_saved_session_startup.py` on an otherwise
idle computer with the existing locked CPython 3.13 runtime and a usable Tk
display. The same interpreter must be able to import both source checkouts;
do not compare results across machines, displays, dependency versions or
workspace modes.

```sh
PYTHONPATH=src xvfb-run -a .venv/bin/python scripts/benchmark_saved_session_startup.py \
  --baseline ../PictureCapture-before --candidate . --mode maximized \
  --mode compact --repeats 4 --json startup-report.json
```

On Windows/macOS, omit `xvfb-run -a` and use the corresponding installed
Python executable and source-path environment setting. The benchmark uses
fresh subprocesses, temporary isolated profiles and a generated 1,000-page,
360,000-reference project (no user scans or session data). It alternates
baseline/candidate trials, times the actual restored project, settled
marker click, the Review action through a successfully accepted native Tk
keystroke, and reference index. It restores the synthetic text through the
same keyboard path and rejects comparisons if source pixels, main Tk display
pixels, crop pixels, original marker coordinates, reference order or final
viewport differ.
The JSON includes the first fresh-process observation separately from the
overall medians, individual timings, package-source fingerprints, and
checkout revision/dirty-state metadata. The fixture copy warms filesystem
cache; this is not a cold-disk measurement, and excludes interpreter launch
and synthetic session writes. `--pages` and `--reference-words` permit quick
smaller tests; `--scan-mode L` or `--scan-mode RGBA` tests grayscale/alpha
scans. For installed-wheel trials, pass the two exact checkout paths and
`--baseline-installed` / `--candidate-installed` pointing to their installed
package roots; package fingerprints are reported independently from checkout
labels. Keep parameters and environment identical in both arms. This is a synthetic
development performance measurement, not a replacement for production
endurance, full platform CI or real-user GUI acceptance.

### First completed failure: diagnostic interpretation

The 96-cycle run's settled RSS rose from 414 MiB (cycle 1) to 2,239 MiB
(cycle 96). The glibc mallinfo2-based nonfree estimate rose from 96 MiB
to 1,681 MiB; settled Tk image count (24), Tcl command count (3,614) and
thread count (1) were unchanged. Logical live Pillow pixels stayed below
4 MiB at the sampled settled checkpoints. These counters do not capture
every native allocation or prove a particular leak. Phase differences
after cycle 5 show the high-resolution navigation group as the largest
mean positive RSS change; that group included fixture generation, initial
project open, sequential and burst navigation. Do not attribute the entire
increase to the page controller without further isolation.

The existing high-resolution diagnostic and endurance workload now emit
separate native allocator/RSS checkpoints after fixture generation, project
open, sequential navigation and burst navigation. They do not force GC or
trim the allocator. Keep the original gate unchanged; compare the same
revision and workload before claiming resolution.

Local Linux run (with Xvfb, English Tesseract and a fixture font installed):

```sh
uv sync --locked --group dev
uv build --wheel
xvfb-run -a uv run --locked python scripts/gui_installed_wheel_smoke.py --endurance-minutes 120
```

Windows/macOS use the same command without xvfb-run, with a usable Tk display
and native Tesseract. The automated two-hour job is Linux only; the other
platforms require their own endurance results for a three-platform claim.

## Experimental existing-marker CPU OCR pool

`PICTURE_CAPTURE_BATCH_OCR_CPU_POOL=1` opts into the existing-marker batch
OCR path with at most two spawned page workers, only for the Tesseract
engine and distinct, validated page/output routes. The default remains
serial. PaddleOCR/GPU jobs and custom callbacks retain their existing
paths. The worker sets `OMP_THREAD_LIMIT=1` locally; it does not change
the GUI process environment. Pause/stop and manual edit ownership use
the existing parallel coordinator.

Before considering a default change, run serial/2-worker comparisons on
identical copied projects with the same OCR engine/language/thread policy.
Record actual distinct worker PIDs, elapsed wall time, child-inclusive
memory, exact PDIC/OCRed bytes, and pause/stop/manual-edit behavior. Include
Windows spawn and real scan acceptance. The experimental switch and a
standalone native OCR benchmark are not end-to-end acceptance evidence.

The installed-wheel serial/two-worker comparison now records a separate
Linux `process_tree_rss` diagnostic at approximately 100 ms intervals, with
root, descendant and combined sampled peaks, sample counts and missing
observations. It includes native OCR subprocesses and other reachable
descendants, not just Python pool workers. It runs for both comparison
arms, not for the endurance loop, and adds some sampling overhead.
These are non-atomic RSS sums (shared pages can be double counted and
short-lived processes missed), not PSS, exact peaks or hard memory limits.
If no descendant is observed, combined and descendant peaks are null.
Other platforms explicitly report unsupported rather than zero memory.
The existing main-process RSS/peak, parity checks and endurance gate are
unchanged. Actual per-platform memory acceptance remains outstanding.

## NVIDIA GPU actual inference

On a real NVIDIA GPU machine, choose the existing locked CUDA profile
compatible with the installed NVIDIA driver and runtime. Example for CUDA
12.6 (not a universal driver recommendation):

```sh
uv sync --locked --no-dev --extra ocr-gpu-cu126
uv run --no-sync python scripts/verify_ocr_environment.py --expect gpu --profile ocr-gpu-cu126
uv run --no-sync python scripts/paddle_gpu_runtime_acceptance.py --device gpu --rounds 32 --output acceptance-gpu
uv run --no-sync python scripts/paddle_gpu_runtime_acceptance.py --device cpu --rounds 32 --output acceptance-cpu
```

Use new output directories for every attempt. Both modes run the same
production OCR channel and synthetic texts in separate processes, using
the same installed runtime, model, font and CPU thread policy. GPU mode
requires a CUDA-capable Paddle build, a visible CUDA device, exact text
recognition, valid boxes/confidence, predictor reuse and positive-duration
kernel events in a profiler trace of warmed OCR itself. Merely detecting a
GPU, allocating VRAM, launching a CUDA API or passing a generic convolution
does not satisfy the gate. A profiler which cannot capture kernel events
fails acceptance; do not replace it with a configuration-only assertion.
The GPU trace is separate from unprofiled timings.

Compare CPU/GPU result.json only when model, text fixtures, font and machine
match. Report warm median, P95 and throughput; don't claim speedup if the
GPU measurement is slower. A small English synthetic workload does not
establish CJK or arbitrary high-resolution dictionary accuracy.
Keep the GPU trace and both JSONs. No real user scan is needed.

No GPU job is launched automatically on self-hosted runners from pull
requests. A trusted maintainer must provide a compatible GPU machine.

## Short navigation memory diagnostic

The separate [Navigation memory diagnostic](../.github/workflows/navigation-memory-diagnostic.yml)
workflow runs the same installed-wheel harness in two independent Linux
jobs: eight high-resolution cycles and eight complete mixed cycles. The
first high-resolution-only diagnostic at `6efb390`
([run 48971443767](https://github.com/chigre/PictureCapture/actions/runs/48971443767/job/150622984747))
completed, but settled RSS rose from 298,917,888 to 386,736,128 bytes and
native nonfree estimate from approximately 67 to 84 MiB. Completion is
not evidence of memory stability. Its workload differs from the original
two-hour mixed run; do not compare their growth rates as a repair percentage.

Both short jobs preserve source/PDIC checks and use the same control-project
settling routine as the formal gate. Record native allocator checkpoints
after current OCR, review, large crop, index and batch OCR as well as
fixture/open/sequential/burst navigation. Compare the workloads at the
same revision to isolate which operation groups add persistent allocation.
These are attribution experiments, not substitutes for the 120-minute
acceptance gate. They do not replace or cancel that gate. No allocator
trimming or forced GC is introduced.

At `f6f839b`, the matched-revision short jobs completed:
[high-resolution](https://github.com/chigre/PictureCapture/actions/runs/48975311087/job/150635316339)
(246,112,256 to 259,977,216 bytes settled RSS) and
[mixed](https://github.com/chigre/PictureCapture/actions/runs/48975311087/job/150635316504)
(434,348,032 to 653,729,792 bytes). Native nonfree estimates grew about
17 and 185 MiB respectively. Different runners and different workloads
preclude a controlled causal comparison. The mixed batch OCR phase's mean
native estimate increase was about 18.1 MiB; this included fixture creation,
project opening, OCR and final page reopening. Those operations now have
separate allocator checkpoints. Fixture-owned pixel buffers are explicitly
closed and source/analysis aliases deduplicated; no change to workload size,
OCR expectations, or endurance thresholds.

At `5596273`, the [mixed diagnostic](https://github.com/chigre/PictureCapture/actions/runs/48976780034/job/150639964590)
showed mean native nonfree changes of +0.20 MiB for batch OCR fixtures,
+17.93 MiB for opening its project, +0.01 MiB during actual batch
recognition, approximately zero for reopening the last page, and
-16.37 MiB on returning to the control project. These are phase differences,
not proven leaks. The recognition phase is not the dominant observed
increase. Settled mixed native nonfree estimates still rose from 96.13
to 281.61 MiB across eight cycles. The
[high-resolution-only job](https://github.com/chigre/PictureCapture/actions/runs/48976780034/job/150639964342)
rose from 67.89 to 84.29 MiB on that estimate.

Investigate the large-project group separately: fixture generation, open,
full traversal, repeated navigation, review open/navigation/close and
pre-crop checkpoints now report the same allocator statistics. The first attempt at explicit visible-row crop closure (`5460e9b`) failed
the existing borrowed-image contract on all three platforms. Revert that
unproven ownership assumption: row replacement drops references as before,
and window disposal drops its crop and row-picture lists without closing
borrowed images. Explicit prefetch ownership and release rules remain intact.
This is a compatibility correction, not a demonstrated resolution of the
sustained growth.

At `a4578ba`, [three-platform CI](https://github.com/chigre/PictureCapture/actions/runs/48980177321)
passed including installed-wheel native OCR. The
[mixed diagnostic](https://github.com/chigre/PictureCapture/actions/runs/48980177301/job/150650934361)
still rose from 96.14 to 294.62 MiB in estimated native nonfree allocation.
These samples used the labelled mallinfo2 fallback, not aggregate malloc_info.
The large-fixture group averaged +13.48 MiB. A local glibc/Pillow 12.3.0
experiment (three 1600x2200 RGB images) reproduced 13.444–13.445 MiB
retained after Image.close while ImageDraw remained alive, released when
the drawing object was dropped. This explains the size of a transient
fixture buffer, not the sustained settled growth. Both text fixture
loops now release their drawing contexts before encoding; the alpha-line
renderer similarly closes its private supersampled and Tk-copy buffers.
No shared review crops are closed by these changes.
A separate earlier 120-minute run at `22e3acf`
([run 48965699035](https://github.com/chigre/PictureCapture/actions/runs/48965699035/job/150604869645))
completed 78 cycles and failed the unchanged RSS gate
(1,376,645,120 bytes growth versus 134,217,728 bytes budget).

An additional historical endurance run at `94df820`
([run 48966972483](https://github.com/chigre/PictureCapture/actions/runs/48966972483/job/150608866855))
completed 108 cycles but failed with 1,943,724,032 bytes sustained RSS
growth against the unchanged 134,217,728-byte budget. The current
investigation does not treat an individual earlier or shorter run as
acceptance. The latest matched diagnostics using mallinfo2 show increasing
arena nonfree allocation, rather than growth in the separately reported
mmap total. The bounded traversal checkpoints now also capture allocator
data and include the cycle number. The XML fallback reports its actual
schema error, not merely its exception class.

An isolated local Python 3.13.5/Pillow 12.3.0/Tk 8.6/Xvfb comparison
decoded the same synthetic 1600x2200 PNG and resized to 800x1100 for
81 iterations per mode. First-to-last mallinfo2 uordblks deltas were
+0.002 MiB (synchronous), -0.001 MiB (one worker thread per decode),
and 0.000 MiB (threaded decode plus Tk PhotoImage). This does not reproduce
full application navigation and cannot exclude a production-path leak.
Line and polygon alpha rendering now share owned antialias and Tk-copy
cleanup, with no change to geometry or compositing.

At `d74fcc5`, [all three platform CI jobs passed](https://github.com/chigre/PictureCapture/actions/runs/48983564716).
The [mixed diagnostic](https://github.com/chigre/PictureCapture/actions/runs/48983564699/job/150661764413)
reported 203.10 to 210.58 MiB estimated nonfree allocation between
traversal pages 16 and 127 in cycle 8 (about 69 KiB per page). The
allocator XML schema is missing the aggregate total/fast row on that
runner; the reported measurements remain explicitly labelled mallinfo2.
The short mixed diagnostic now observes the original first 16 navigation
calls in cycle 2 through scoped test-only method wrappers. Method deltas
are process-wide, inclusive and overlapping, not additive or proof of a
leak. The formal endurance path does not install these wrappers. REF
overlay rendering uses the same private-buffer Tk-copy owner as line/PPP
rendering; thumbnail publication explicitly closes only its resize copy.


At `4b356a1`, the [complete 120-minute run](https://github.com/chigre/PictureCapture/actions/runs/48987315159/job/150673669728)
completed 108 cycles in 7,261.367 seconds but failed the unchanged RSS gate:
1,934,491,648 bytes sustained growth versus 134,217,728 bytes budget.
Settled native nonfree estimates rose from 86,948,064 to 1,941,716,752
bytes while Tk image (24) and Tcl command (3,614) counts were unchanged.
The later [mixed diagnostic at `2663849`](https://github.com/chigre/PictureCapture/actions/runs/48999145959/job/150711409268)
rose from about 82.9 to 199.8 MiB estimated nonfree allocation over eight
cycles. The first 16 instrumented navigation calls in cycle 2 showed
43,167,104 bytes inclusive net allocation inside redraw, but only 950,608
bytes net across the navigation calls as a whole. Do not equate the
redraw delta with retained memory. The existing bounded method probe now
also records entry/appearance/tooltip rendering, display-photo lookup
and Canvas item creation/deletion, separating positive and negative
per-call deltas. These totals remain overlapping, process-wide diagnostic
estimates, not additive leak measurements. The formal gate is unchanged.


At `85b59ba`, the [mixed diagnostic](https://github.com/chigre/PictureCapture/actions/runs/49003691659/job/150726140900)
showed estimated native nonfree allocation of 48,158,416 to 54,990,464
bytes across eight cycles (6.52 MiB growth versus 116.65 MiB at
`4dc5044`, on separate runners with the same labelled mallinfo2 method).
The instrumented 16-page traversal made zero ruler line/text/rectangle
creation calls, versus 12,928/1,216/48 before retaining the ruler layer;
the total navigation allocator delta was 3,184 versus 951,200 bytes.
Mixed settled RSS changed from 378,580,992 to 386,883,584 bytes.
The [high-resolution-only diagnostic](https://github.com/chigre/PictureCapture/actions/runs/49003691659/job/150726141220)
reported 46,836,272 to 47,221,024 bytes estimated native nonfree allocation.
These short results support ruler churn as a major contributor, but do not
prove causality across runners or replace the two-hour RSS gate. Mixed
navigation median latency did not clearly improve. Ruler size/style changes
now also update the same native items in place, with fresh-render parity,
failure cleanup and real Tcl item identity checks. The native ruler check
runs after any endurance or short diagnostic measurement.


At `4a9f94f`, the [mixed diagnostic](https://github.com/chigre/PictureCapture/actions/runs/49005500466/job/150732000075)
showed 47,615,712 to 51,117,264 bytes estimated native nonfree allocation
(3.34 MiB growth); the [high-resolution diagnostic](https://github.com/chigre/PictureCapture/actions/runs/49005500466/job/150731999781)
showed 46,687,264 to 46,873,616 bytes (0.18 MiB growth). The independent
[three-platform CI](https://github.com/chigre/PictureCapture/actions/runs/49005500495)
and both native ruler parity checks passed. The 16-page navigation
diagnostic still created no ruler items, with 3,824 bytes process-wide
net allocator change. Mixed RSS rose 48,521,216 bytes from first to last
settled sample; these independent eight-cycle runs are not formal
endurance acceptance. Color-only ruler changes now use at most two
tag-level Tcl configuration calls without any coordinate updates.


The first complete post-ruler-retention [120-minute run at `85b59ba`](https://github.com/chigre/PictureCapture/actions/runs/49003691689/job/150726141371)
completed 105 cycles in 7,211.385 seconds. It still failed the unchanged
RSS gate: 163,573,760 bytes sustained growth versus 134,217,728 allowed
(approximately 28 MiB above budget). Settled native nonfree estimates rose
from 48,145,408 to 124,500,304 bytes. For comparison, the independent
[pre-retention run at `4dc5044`](https://github.com/chigre/PictureCapture/actions/runs/49001456443/job/150718952286)
completed 93 cycles with 1,718,448,128 bytes sustained RSS growth.
The reduction is substantial but does not establish acceptance or causal
attribution across runners.

In cycles 10–105 of the post-retention run, mean native nonfree change
during full large-project traversal was approximately -0.003 MiB;
the six review navigation steps between review-open and review-navigated
checkpoints averaged +0.694 MiB in total per cycle. Review close released
most of the combined review-open/navigation allocation. These overlapping
phase observations do not prove a review leak. The bounded mixed
diagnostic now instruments those same six review navigation steps in
cycle 2 using the existing scoped probe, separating parent and review
methods. No extra navigation, altered edit/PDIC assertions, allocator
trimming, or instrumentation of the formal endurance workload.


The [bounded review navigation diagnostic at `4a37244`](https://github.com/chigre/PictureCapture/actions/runs/49016666289/job/150768296392)
reported a process-wide net allocator delta of -10,329,424 bytes for the
six review navigations in cycle 2. Inclusive review render and appearance
deltas overlap concurrent prefetch and are not evidence of a leak in any
specific method. Source review independently found duplicate wheel bindings:
the crop builder bound its host and sequence label, then the row renderer
bound both again. Each replacement registers another Tcl callback until
widget destruction. The crop builder now owns all three crop-side widgets'
wheel bindings, while the row renderer owns only the five editor-side
widgets. Six redundant registrations per row are removed without changing
the original wheel callbacks or event sequences. Remaining growth is not
attributed to these registrations without measurement.


At `a6ce9c8`, all three platform CI jobs passed
([49018714408](https://github.com/chigre/PictureCapture/actions/runs/49018714408)).
The [eight-cycle mixed diagnostic](https://github.com/chigre/PictureCapture/actions/runs/49018714444/job/150774917105)
reported 47,731,552 to 52,501,632 bytes estimated native nonfree allocation
(4.55 MiB growth), with settled Tcl command counts unchanged at 3,614.
The [high-resolution diagnostic](https://github.com/chigre/PictureCapture/actions/runs/49018714444/job/150774916842)
reported 46,766,048 to 47,243,872 bytes (0.46 MiB growth). These
independent short runs do not establish a memory benefit from removing
duplicate bindings. Ordinary review row construction no longer creates a
temporary native measurement font or computes an unused editor width;
the original and simplified editor font tuples are each constructed once
per nonempty page instead of once per row. Grid width, crop widths,
appearance callbacks and explicit font-setting application are unchanged.


The second complete CPU endurance pass at `c380b21`
([49013564758](https://github.com/chigre/PictureCapture/actions/runs/49013564758/job/150758294692))
completed 81 cycles in 7,234.411 seconds, with 16,929 navigations,
82,944 verified crop images and 2,592 exact OCR texts. Sustained RSS
growth was 126,771,200 bytes against the unchanged 134,217,728-byte
budget. The remaining margin was only about 7.1 MiB; independent runners
and different completed cycle counts prevent a causal comparison of
throughput or memory improvement. The newer session, font and bookmark
changes passed all three platform CI jobs at `d34eb1d`
([49024948519](https://github.com/chigre/PictureCapture/actions/runs/49024948519));
their own full endurance result remains pending.


### Further full-run evidence

| Revision | Cycles | Sustained RSS growth (bytes) | Result | Run |
| --- | ---: | ---: | --- | --- |
| `4a37244` | 83 | -15,699,968 | pass | [49016666327](https://github.com/chigre/PictureCapture/actions/runs/49016666327/job/150768296462) |
| `a6ce9c8` | 109 | 74,645,504 | pass | [49018714536](https://github.com/chigre/PictureCapture/actions/runs/49018714536/job/150774917287) |
| `d5d9dab` | 96 | 189,497,344 | fail | [49022200786](https://github.com/chigre/PictureCapture/actions/runs/49022200786/job/150786253910) |
| `d35d6c5` | 112 | 188,223,488 | fail | [49023521994](https://github.com/chigre/PictureCapture/actions/runs/49023521994/job/150790531779) |
| `aaafcae` | 106 | 109,060,096 | pass | [49023605028](https://github.com/chigre/PictureCapture/actions/runs/49023605028/job/150790805515) |
| `d34eb1d` | 97 | 139,603,968 | fail | [49024948525](https://github.com/chigre/PictureCapture/actions/runs/49024948525/job/150795181175) |

All six completed the requested duration under the unchanged 134,217,728-byte
budget rule. Across the eight full runs since ruler geometry reuse, five
passed and three failed. The gate is not consistently satisfied. At
`d34eb1d`, settled native nonfree allocation grew from 47,730,256 to
84,991,152 bytes. Mean inclusive phase differences in cycles 10–97 were
+15.178 MiB for large review open, +2.747 MiB for navigation, and
-17.708 MiB for close (net +0.217 MiB); these overlapping process-wide
measurements do not establish individual allocation ownership.
The empty OCR-choice row now reuses its four existing disabled buttons
only when actual options and empty commands agree. Changed or populated
choices retain the prior reconstruction path. This removes a verified
source of widget churn, not a proven cause of the remaining RSS growth.


### Cross-run settled trend analysis (2026-12-13)

Reanalysis of the six completed runs in the preceding table: 603 complete
cycles, 15,678 phase samples, all labelled mallinfo2. Fit a separate ordinary
least-squares slope to each run's settled samples from cycle 10 onward.
Review lifecycle deltas compare the pre-review and post-close checkpoints
within each selected cycle. Units below are MiB per cycle.

| Revision | RSS slope | Native nonfree slope | Native free slope | Mean review lifecycle nonfree delta |
| --- | ---: | ---: | ---: | ---: |
| 4a37244 | 0.7786 | 0.3421 | 0.1372 | 0.1532 |
| a6ce9c8 | 0.6481 | 0.3311 | 0.1931 | 0.2359 |
| d5d9dab | 1.1540 | 0.3455 | 0.6105 | 0.2379 |
| d35d6c5 | 1.3843 | 0.3024 | -0.1327 | 0.2355 |
| aaafcae | 1.0450 | 0.3289 | 0.4642 | 0.2390 |
| d34eb1d | 1.3083 | 0.3249 | 0.4457 | 0.2169 |

Nonfree trends overlap between passes and failures, while RSS trends
differ. The native free slope is negative in one failing run, so free
space cannot simply be equated to resident memory. These estimates support
further investigation of review lifecycle allocations and allocator
retention, but do not identify allocation ownership or establish causation.
The original gate compares medians of cycles 3–5 and the last three cycles,
with a budget of max(128 MiB, 25% of baseline); neither the slopes nor
first-to-last RSS changes substitute for that gate.

For repeatable offline analysis of one complete mixed phase log:

```sh
python scripts/analyze_endurance_log.py production-endurance.log --start-cycle 10
```

The tool rejects inconsistent phase sequences, incomplete selected runs,
invalid metrics and mixed allocator measurement methods. It reports
diagnostic estimates only, not acceptance, and does not run or modify
the workload. Use separate reports for separate revisions and methods.


### Completed subsequent endurance runs and persistent-thread observation

| Revision | Cycles | Sustained RSS growth (bytes) | Result | Run |
| --- | ---: | ---: | --- | --- |
| 9e7428b | 98 | 301,219,840 | fail | [49038184487](https://github.com/chigre/PictureCapture/actions/runs/49038184487/job/150837942587) |
| 815520e | 82 | 34,607,104 | pass | [49040130105](https://github.com/chigre/PictureCapture/actions/runs/49040130105/job/150844282589) |
| 93644ff | 115 | 165,588,992 | fail | [49041448995](https://github.com/chigre/PictureCapture/actions/runs/49041448995/job/150848577645) |
| f08a22e | 97 | 128,303,104 | pass | [49041830980](https://github.com/chigre/PictureCapture/actions/runs/49041830980/job/150849837720) |
| 60bd33d | 97 | 170,967,040 | fail | [49043557105](https://github.com/chigre/PictureCapture/actions/runs/49043557105/job/150855403910) |
| 42d88e0 | 98 | 219,529,216 | fail | [49044519226](https://github.com/chigre/PictureCapture/actions/runs/49044519226/job/150858554978) |

All six completed the duration; their budget was 134,217,728 bytes.
Seven of 14 completed post-ruler-reuse runs passed. The gate remains
inconsistently satisfied. These six logs contain 587 complete cycles
and 15,262 phase rows; native nonfree slopes from cycle 10 range from
0.3319 to 0.3476 MiB/cycle, regardless of acceptance.

In the five runs with aggregate malloc_info, the two passing runs
retained 13 arenas and one Python thread at every settled sample.
All three failing runs transitioned from 13 to 14 arenas at the
high-resolution-navigation checkpoint (93644ff cycle 41, 60bd33d
cycle 6, 42d88e0 cycle 16), with two Python threads and adjacent free
space increases of 42,505,937, 42,512,801 and 72,725,818 bytes,
respectively. Their two-thread settled state persisted thereafter.
The thread count first remained elevated before the arena transition.
This association across independent runs does not establish causation,
the identity of the thread, or allocation ownership. The earlier
mallinfo2-only run cannot report arena count. Thread counts represent
Python threading, not all native threads.

The phase sampler now records bounded non-main Python thread names,
native IDs, daemon status, and module/function stacks when more than
one Python thread is observed. It does not record frame locals or
source paths, retain frame objects, join/cancel workers, force garbage
collection, or alter the production workload or acceptance rule.
Use this diagnostic to identify persistent workers or blocked
finalizers before changing concurrency or allocation policy.

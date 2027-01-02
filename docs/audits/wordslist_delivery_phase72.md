# Phase 72: reference words delivery ownership and UI budget

The existing background reader still built a list copy and membership set
in its Tk completion callback. A 360,000-word synthetic list requires a
median 28.58 ms for these two allocations (20 alternating local timings).
Moving those allocations into the worker makes the delivery handoff a
reference assignment (about 0.002 ms in that isolated timing). This is
not total reload time, end-to-end startup time or guaranteed Tk speedup;
GIL scheduling, prior-container destruction, persistence and redraw still
cost time. No caching or skipped source reads, and no change to encoding,
word order, duplicate retention, or lookup membership.

The result is a private list and matching set. Only the same loaded project
with the same captured configured wordslist path may adopt it. Competing
same-key asynchronous generations remain handled by the existing worker
runtime. A changed path rejects a stale success and stale error; a changed
project rejects without touching the current status. Explicit selection still
sets the chosen path only on successful delivery. Persistence/redraw and
callback order are otherwise unchanged; this is not an atomic settings
publication transaction or a guarantee against an external same-path file
replacement. Synchronous reload behavior unchanged.

Seven regression instances cover thread-side preparation, two stale
configuration cases, project switch, explicit selection, missing file and
current failure. Full repository/GUI validation required. This is an
unpublished child candidate of the Phase 71 image optimization; do not
cancel an in-flight exact-head CI to publish it.

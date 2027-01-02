# Phase 75 — consolidate settings and reference-selection reliability

This is the linear child of Phase 74's saved-state/refresh separation.
Other unpublished Phase 73 candidates are superseded, not replayed.
Keep the Phase 74 reload-on-path/rules-change condition.

For a persist-enabled asynchronous reference selection, prepare a copy of
current settings and persist its proposed path before adopting the private
list/set or changing either live path. On write failure, retain the previous
live list and both path values; mark the loaded project's settings
publication uncertain. Do not attempt a blind disk rollback. The existing
Settings Center and the asynchronous persist-enabled chooser now share the
same project-identity fence, including a fence established while a reader
was running. Read-only reload remains allowed. This is NOT a global writer
lock: main-window quick settings, synchronous compatibility loaders and
external programs can still write. Reload/inspect disk after uncertainty.
No durable transaction or guaranteed cross-process isolation.

The three existing font-family controls reuse one identical sorted inventory
per Settings Center. Fresh dialog obtains a fresh inventory. No change to
font filtering, order, defaults or editable values.

Five added selection/fence test instances and one font-inventory test.
Existing Phase 72 tests retain their original assertions. Phase 74 has ten
additional regression instances. Full native GUI, architecture guards and
locked-platform CI remain required. No dependency/security gate change.

# Phase 74 — separate saved settings from post-save refresh

The old Settings Center save caught UI refresh errors in the same handler
as disk publication failures. It fenced the project and the lifecycle
restored old in-memory fields even after all native file writers returned
successfully. The form now records its successful input baseline before
post-save presentation effects; those effects report a separate warning.
Each effect is attempted independently. A clean retry refreshes UI without
re-publishing the saved draft; a failed synchronous wordslist dispatch is
remembered for that retry. Asynchronous worker errors retain their existing
callback behavior. A dialog-close error does not imply an unsaved draft.
This does not establish a durable multi-file transaction: publication
failures still take the existing conservative uncertainty path.

Unrelated settings edits no longer reread a large reference list solely
because a setting was saved. Keep reload on path changes, rules changes,
initial legacy save and pending dispatch retry. Explicit reference selection
and synchronous loading remain unchanged. An external same-path edit needs
an explicit reference reload; no cache or automatic file watcher added.

Native integrated crop preparation (including latest-settings merge) is
read-only. ValueError raised there is tagged as prepublication validation,
so a rejected draft remains editable and retryable. Errors from the actual
crop writer retain the existing uncertainty fence; other unclassified
exceptions remain conservative. Preserve SECTION ownership and all cross-field
validation. No disk schema or project defaults change.

Six isolated post-save helper tests executed locally (Python 3.13.5).
Four additional repository cases cover actual form save/refresh retry,
path-change dispatch retry, crop validation and autosave warning. Full
native GUI, architecture guards and locked-platform CI still required.

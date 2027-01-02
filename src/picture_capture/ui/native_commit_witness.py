"""Bounded matching of witnessed native Unicode commits; no widget mutation."""
from dataclasses import replace


# Optional repair of mixed renderings is deliberately bounded. The established
# full-loss and uniform-double-placeholder paths retain their existing limits.
_MAX_COMMIT_SCALARS = 256
_MAX_BURST_SCALARS = 32
_MAX_BURST_SECONDS = .030


def matches_native_damage(observed: str, committed: str) -> bool:
    """Accept only a complete, nonempty rendering of the known native text.

    BMP characters must be literal. Each supplementary scalar may be intact,
    or represented by one or two identical replacement glyphs. No dropped
    fragments, arbitrary substitutions or normalization are inferred here.
    The caller must separately prove the editor, native message and context.
    """
    if (not committed or len(committed) > _MAX_COMMIT_SCALARS
            or not len(committed) <= len(observed) <= 2 * len(committed)
            or observed == committed):
        return False
    positions = {0}
    for char in committed:
        tokens = (char,) if ord(char) <= 0xffff else (char, "?", "??", "\ufffd", "\ufffd\ufffd")
        positions = {start + len(token) for start in positions for token in tokens
                     if observed.startswith(token, start)}
        if not positions:
            return False
    return len(observed) in positions


def take_native_commit_batch(queue):
    """Combine only consecutive direct WM_CHAR scalars with one frozen witness.

    A poll may see several native surrogate pairs before Tk can be inspected.
    Reconstruct their concatenated commit, never merge separate IME reports,
    different widget/focus owners or independently observed snapshots.
    """
    first = queue.popleft()
    if (first.source != "wm_char" or not first.allow_dropped
            or first.previous is None or len(first.text) != 1):
        return first
    parts = [first.text]
    last = first
    while queue and len(parts) < _MAX_BURST_SCALARS:
        candidate = queue[0]
        if (candidate.source != first.source or not candidate.allow_dropped
                or candidate.previous is not first.previous
                or candidate.target_hwnd != first.target_hwnd
                or candidate.native_focus_hwnd != first.native_focus_hwnd
                or len(candidate.text) != 1
                or not last.created_at <= candidate.created_at <= first.created_at + _MAX_BURST_SECONDS):
            break
        last = queue.popleft()
        parts.append(last.text)
    if len(parts) == 1:
        return first
    return replace(first, text="".join(parts), created_at=last.created_at)

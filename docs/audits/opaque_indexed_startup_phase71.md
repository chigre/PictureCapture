# Phase 71 — owned opaque indexed PNG conversion

## Scope

The current startup readiness profile includes a 171 ms project scan-decode
stage (nested normalization 141 ms). These are inclusive, not additive.
Optimize one narrow leaf: the owned single-frame opaque P-mode PNG decoder
with an RGB palette and identity EXIF orientation. The previous canonical
route cloned its entire index plane using ImageOps.exif_transpose before
expanding it to RGB. Direct RGB conversion detaches the pixels and preserves
metadata. The original decoder is retired by the existing ownership adapter.
Public normalizers, other formats, alpha tables, binary transparency,
orientation transformations, injected normalizers and grayscale proof remain
unchanged. No new private Pillow API or saved configuration is introduced.

## Local diagnostic

Python 3.13.5, Pillow 12.3.0 (not production lock 13.0.0), NumPy, synthetic
indexed PNG in memory. Exact helper extracted into a standalone module;
compare against ImageOps.exif_transpose + convert, the opaque canonical
branch. 16 combinations (1/2/4/8-bit palette, colored/gray, absent/identity
orientation) matched all pixels, mode, size, info and EXIF. Ten fallback
checks (seven EXIF transformations, two alpha types, plain P image) returned
None. 14 alternating paired timings, 3600x4400 colored palette PNG, already
loaded, timed conversion only: median 38.208 ms old, 30.252 ms candidate
(20.8% reduction). Not end-to-end startup timing, not native scan evidence,
not production-version evidence. New repository tests exercise actual
adapter and canonical functions; full locked-platform CI required.

## Release boundary

Keep the preceding Unicode ReviewWindow integration candidate in its own
published revision. This change is a separate candidate, not pushed until
the preceding exact-head CI is complete. No security scanner change.

# Pillow GHSA-rr9w-vmjp-9cg9 — upstream-blocked dependency finding

Status reviewed 2026-12-28 against the GitHub Advisory Database.

| Item | Finding |
|---|---|
| Advisory | GHSA-rr9w-vmjp-9cg9 / CVE-2026-137940 |
| Locked package | Pillow 13.0.0 |
| Affected range | <= 13.0.0 |
| Official patched release | None listed at review time |
| Vulnerable operation | ImageMath integer divide/modulo on a mode-I image, including INT32_MIN divided/modulo by -1 |
| Repository usage | Pillow is used for image decoding, raster conversion and drawing; repository code search found no ImageMath import/call |
| Current response | Do not claim fixed, downgrade, vendor an unreviewed upstream commit, or suppress the scanner. Keep the security check red until a patched release is published. |

The advisory describes a specific ImageMath operation, not every Pillow
image-open or image-conversion call. Repository search found no ImageMath
reference; this is a code-path observation, not a claim that the dependency is
free of all vulnerabilities. Pillow remains a real runtime dependency and
user-supplied images are decoded, so the package must still be upgraded when
the upstream release containing the fix is available.

The dependency-remediation workflow attempted uv lock --upgrade-package
pillow but resolved the same 13.0.0 version; its subsequent advisory scan
correctly failed. The locked-dependency audit also correctly failed on the
same finding. Do not turn either gate green through an allowlist or workflow
skip. Re-run the advisory lookup and lock resolution after an upstream fixed
release is published, then run full cross-platform tests and image-decoding
smoke tests.

Evidence: official GitHub Advisory Database, GHSA-rr9w-vmjp-9cg9, published
2026-12-22; repository-wide GitHub code search for ImageMath returned no
matches; source search for Pillow imports confirms active decoding/rendering
use. Reviewed 2026-12-28.

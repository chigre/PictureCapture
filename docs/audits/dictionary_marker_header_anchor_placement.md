# Dictionary marker placement: preserve anchors above the configured body start

The visual pattern anchors for X画 and X部 can be in the page header, above the ordinary
body start_y used by entry geometry. Marker placement must therefore use the
canonical page bounds, not clamp the anchor to geometry.top. Auxiliary lines
are allowed above geometry.top, and the SECTION interval begins above the X部
label while still ending at the configured geometry bottom.

Current visual matching excludes footer candidates beyond geometry.bottom before choosing the first SECTION. Final glyph boxes are trimmed against their own visible ink; line gaps are proportional to detected glyph height rather than a fixed nominal body character size. Header anchors remain eligible above geometry.top. These are engineering defaults pending real-scan acceptance.

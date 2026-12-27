# Dictionary marker placement: preserve anchors above the configured body start

The OCR anchors for X画 and X部 can be in the page header, above the ordinary
body start_y used by entry geometry. Marker placement must therefore use the
canonical page bounds, not clamp the anchor to geometry.top. Auxiliary lines
are allowed above geometry.top, and the SECTION interval begins above the X部
label while still ending at the configured geometry bottom.

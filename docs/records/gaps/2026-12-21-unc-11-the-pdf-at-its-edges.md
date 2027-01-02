# UNC-11: the PDF at its edges (21 December 2026)

<!-- docs-paths: historical -->

This was a section of the gap ledger, moved out of it on 2 January 2027 and unchanged, so that
[docs/gaps.md](../../gaps.md) carries only what is open. Its paths, counts and dates are as they were when it was
written.

UNC-11 was raised when the renderer measured wrapping by character count and placed the footer page number from a per-character estimate, so a long unbroken path could pass the right margin and a three-digit page count could drift into the left footer. The renderer now measures glyph metrics (`backend/src/tracex/infrastructure/render/pdf/page.py`), and the question left open was whether the page actually holds at its edges. Sameh answered it by observation at `ff45c4bcefebdb7203181b9536b02f8425be9bda`, on two artifacts, and changed no code.

A 272-page synthetic report carries a 200-character path wrapped in a paragraph, code in Japanese, Chinese and Korean rendered visibly, three-digit footers clear and right-aligned on the pages inspected, and an all-page span and ink check with no overflow. Its findings table was drawn with a 339pt `Location` column chosen by that document, so it says nothing about production table width.

A separate one-page render puts the same 200-character path in a findings row at production widths (`_findings_table` in `backend/src/tracex/infrastructure/render/pdf/document.py`: the `Location` column is 117pt and the columns sum to `CONTENT_WIDTH` 499.0, ending on the 547.0pt right margin). The path broke to nine lines inside that column, the widest right edge measured 539.89pt with no piece crossing into the neighbouring cell or the margin, and the text spans read back out of the PDF agreed with the layout.

What this does not establish: a report rendered from a live review rather than a synthetic body; a row taller than the page; a table that breaks across pages; a cell whose content is CJK; and any page geometry beyond the column set measured here.

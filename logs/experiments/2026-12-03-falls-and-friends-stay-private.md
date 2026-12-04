# 2026-12-03 — Falls get their own private reel; falls and friends never go public

Branch `highlights/falls-private-v1`, stacked on `highlights/ski-site-collection-v1` (#142).

## Owner decisions
- 2026-12-03: falls he wants to watch again are **kept** (keep + crash tick), collected into a
  falls reel for himself, and **never posted** to the website. Only his best highlights from
  across the mountain go public.
- 2026-12-02: moments with a friend or companion stay off the public site.

## What changed
- `reel --falls`: every kept fall of a sport, whatever its rating (highlight, keep, memory),
  friends included, with the line before it when linked. Written to `falls-reels/`.
- Highlight reel (default): no falls, no friend moments. A linked sequence plays whole only if
  no part is a fall or friend moment; otherwise the other parts play on their own trims.
  Before this, a line + crash sequence played whole, so the crash reached the public reel.
- `collection`: falls and friend moments held back by default (`heldBack` counts); a reel
  containing either is refused; `friend` is no longer a public category (taxonomy v2).
- The label snapshot still holds every label, now with a `private` field (snapshot v2), so
  the training/evaluation set is unchanged in coverage.

## Status
Implemented; synthetic CI passed (tests/test_highlight_exports.py, 13 tests, real ffmpeg on
synthetic video). Not yet run on owner footage. The website's unlisted yard-sale page
(sids-neural-net #208) is now always empty and should be removed there.

"""A sport's kept moments, organised the way the owner organised them, for his website and for
the models that will later learn that organisation.

The organisation is entirely the owner's: a moment's categories are the boxes he ticked in
review ("speed", "jump", "powder"...), a crash he ticked makes it a failure, and his rating
decides whether it is a highlight. Nothing here is inferred; model labels may be added later as
a separate, clearly sourced field and are never mixed into these.

Two outputs, from one selection:

* the site collection (public): `collection.json` plus `media/`, the web files Klip already
  exported (<= 1080p, no camera metadata), with titles, dates and places from the roster. No
  file names, file hashes or review notes unless asked for. Falls (a ticked crash) and
  moments with a friend in them never reach it unless explicitly asked for: falls go to a
  private falls reel instead, and a linked sequence is only offered whole when none of its
  parts is a fall or a friend moment.
* a label snapshot (private, stays in reports/): one line per moment with its source hash,
  window, labels and the evidence behind them, frozen under a content-addressed name. This
  is the training and evaluation set for any model that should learn to sort footage the
  same way; outings give the disjoint splits.
"""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
from pathlib import Path

COLLECTION_VERSION = "klip-site-collection-v1"
SNAPSHOT_VERSION = "klip-owner-label-snapshot-v2"  # v2: private (friend) labels kept
TAXONOMY_VERSION = "klip-site-taxonomy-v2"  # v2: friend is private, not a category

# Ticks that describe the footage, not what it is about: never a public category.
NOT_A_CATEGORY = frozenset({"nothing_special", "bad_footage", "lift_or_line"})
# A tick that makes a moment a fall: kept, exported, in the private falls reel and the label
# snapshot; never in the highlight reel or on the website unless explicitly asked for.
FAILURE_TICKS = frozenset({"crash"})
# A tick that keeps a moment private: someone the owner knows is in it (his decision,
# 2026-12-02). Kept and labelled, never public by default, and never a public category.
PRIVATE_TICKS = frozenset({"friend"})


def taxonomy(ticks: list[str]) -> dict:
    """The public categories for a sport, in the order its review page lists them."""
    return {"version": TAXONOMY_VERSION,
            "categories": [t for t in ticks
                           if t not in NOT_A_CATEGORY | FAILURE_TICKS | PRIVATE_TICKS],
            "failure": sorted(FAILURE_TICKS & set(ticks)),
            "private": sorted(PRIVATE_TICKS & set(ticks)),
            "excluded": sorted(NOT_A_CATEGORY & set(ticks))}


def select(library: dict, *, sport: str, purposes: tuple[str, ...]) -> list[dict]:
    """Kept, settled moments of a sport, best first (starred best, then rating, then Klip's
    own order). Conflicts (kept once, skipped once) and bad footage stay out."""
    rows = [m for m in library["moments"]
            if m.get("sport") == sport and m["tier"] in ("owner_best", "owner_keep")
            and not m["conflict"] and m.get("purpose") in purposes
            and "bad_footage" not in (m.get("what") or [])]
    order = {m["id"]: i for i, m in enumerate(library["moments"])}
    return sorted(rows, key=lambda m: (m["tier"] != "owner_best", -(m.get("stars") or 0),
                                       order[m["id"]]))


def is_fall(m: dict) -> bool:
    return bool(set(m.get("what") or []) & FAILURE_TICKS)


def is_private(m: dict) -> bool:
    return bool(set(m.get("what") or []) & PRIVATE_TICKS)


def public(rows: list[dict], *, include_falls: bool = False,
           include_friends: bool = False) -> tuple[list[dict], dict]:
    """What may go public, and how many were held back and why. A moment that is both a fall
    and a friend moment counts once, as a fall."""
    kept, held = [], Counter()
    for m in rows:
        if is_fall(m) and not include_falls:
            held["falls"] += 1
        elif is_private(m) and not include_friends:
            held["friends"] += 1
        else:
            kept.append(m)
    return kept, {"falls": held["falls"], "friends": held["friends"]}


def sequence_is_public(seq: dict | None, by_id: dict, *, include_falls: bool = False,
                       include_friends: bool = False) -> bool:
    """A linked sequence plays whole in public only if every part may go public on its own:
    otherwise the line before a fall would carry the fall onto the page."""
    if not seq:
        return False
    for mid in seq.get("members") or []:
        m = by_id.get(mid)
        if m is None or (is_fall(m) and not include_falls) or (
                is_private(m) and not include_friends):
            return False
    return True


def labels_of(m: dict, tax: dict) -> tuple[list[str], bool]:
    what = set(m.get("what") or [])
    return [c for c in tax["categories"] if c in what], bool(what & set(tax["failure"]))


def snapshot(rows: list[dict], tax: dict, *, sport: str, library_version: str) -> dict:
    """The owner's organisation of these moments as a frozen, citable label set."""
    lines = []
    for m in rows:
        labels, failure = labels_of(m, tax)
        lines.append({
            "momentId": m["id"], "sourceSha256": m["sourceSha256"],
            "startMs": m["startMs"], "endMs": m["endMs"], "windowBasis": m.get("windowBasis"),
            "sport": sport, "outing": m.get("outing"), "day": m.get("day"),
            "heldOut": bool(m.get("heldOut")),
            "labels": labels, "failure": failure,
            "private": sorted(set(m.get("what") or []) & set(tax.get("private") or [])),
            "purpose": m.get("purpose"),
            "tier": m["tier"], "stars": m.get("stars"),
            "sequence": m.get("sequence"), "labelSource": "owner",
            "evidence": m.get("evidence") or []})
    body = "".join(json.dumps(x, sort_keys=True) + "\n" for x in lines)
    digest = sha256(body.encode()).hexdigest()
    card = {"version": SNAPSHOT_VERSION, "sha256": digest, "taxonomy": tax, "sport": sport,
            "libraryVersion": library_version, "moments": len(lines),
            "outings": len({x["outing"] for x in lines}),
            "byLabel": dict(Counter(lab for x in lines for lab in x["labels"])),
            "failures": sum(x["failure"] for x in lines),
            "private": sum(1 for x in lines if x["private"]),
            "unlabelled": sum(1 for x in lines if not x["labels"] and not x["failure"]),
            "note": "Owner labels only (review ticks and ratings). Split by outing, never by "
                    "moment, when training or evaluating a model on these."}
    return {"card": card, "body": body}


def write_snapshot(folder: Path, snap: dict) -> Path:
    """Frozen under its content hash: the same labels reuse the file, new labels make a new
    one, and no earlier snapshot is ever rewritten."""
    card = snap["card"]
    stem = f'{card["sport"]}-{card["sha256"][:12]}'
    folder.mkdir(parents=True, exist_ok=True)
    data, meta = folder / f"{stem}.jsonl", folder / f"{stem}.card.json"
    if not data.is_file():
        tmp = data.with_suffix(".jsonl.tmp")
        tmp.write_text(snap["body"], encoding="utf-8")
        tmp.replace(data)
    if not meta.is_file():
        tmp = meta.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(card, indent=2), encoding="utf-8")
        tmp.replace(meta)
    return data

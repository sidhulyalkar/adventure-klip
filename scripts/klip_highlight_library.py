#!/usr/bin/env python3
"""The highlights library: every moment you have judged worth keeping, in one place.

    build           gather grid keeps and stars, tap preferences, gallery trims, highlights-
                    page answers and (optionally) verified search proposals into moments
    top             the best moments so far, per sport
    page            one review page of the library (rate 1-5, trim, tick what it shows, note);
                    with --trusted-source-root, moments no review clip covers are cut from the
                    original with a few seconds of context, so every moment can be watched
    import-answers  store that page's answers; the next build picks them up
    conflicts       moments you have both kept and skipped, with every answer you gave
    settle          your final word on one of them (keep / maybe / skip)
    export          cut each kept moment exactly to its window from the original: a master at
                    full resolution, a 1080p web file without camera metadata, a poster frame
    showcase        the best exported moments as a dark gallery page plus highlights.json and
                    media/, ready to copy into a website (nothing is uploaded)
    reel            one compilation video of a sport's exported highlights, in the order they
                    happened, with a chapter per day (e.g. every ski highlight, day by day)
    collection      every kept moment of a sport, sorted into the categories you ticked, with
                    crashes apart, for the website (collection.json + media/); also freezes
                    those labels as a private snapshot for training models later

Reads the ledgers and the review clips; never writes a ledger except through
import-answers (append-only owner labels). Camera originals are only read, only under
--trusted-source-root, and only if unchanged since they were hashed.

    R="$WS/reports"; L="$R/owner-ledgers"; SRC=/Volumes/Sid_DJI_SSD
    $PY scripts/klip_highlight_library.py build --reports "$R" --ledgers "$L"
    $PY scripts/klip_highlight_library.py top --reports "$R"
    $PY scripts/klip_highlight_library.py page --reports "$R" --trusted-source-root "$SRC"
    $PY scripts/klip_highlight_library.py import-answers --reports "$R" --answers ~/Downloads/highlight-answers-<deck>.json
    $PY scripts/klip_highlight_library.py build --reports "$R" --ledgers "$L"     # picks up the trims
    $PY scripts/klip_highlight_library.py export --reports "$R" --trusted-source-root "$SRC" --dry-run
    $PY scripts/klip_highlight_library.py export --reports "$R" --trusted-source-root "$SRC"
    $PY scripts/klip_highlight_library.py showcase --reports "$R" --ledgers "$L" --limit 12
    $PY scripts/klip_highlight_library.py reel --reports "$R" --ledgers "$L" --sport ski --dry-run
    $PY scripts/klip_highlight_library.py reel --reports "$R" --ledgers "$L" --sport ski
    $PY scripts/klip_highlight_library.py collection --reports "$R" --ledgers "$L" --sport ski
"""
from __future__ import annotations

import argparse
from contextlib import nullcontext
import hashlib
import html
import json
import os
from collections import Counter
from pathlib import Path
import shutil
import subprocess
import sys

from adventure_intelligence import animal_notes as notes
from adventure_intelligence import highlight_library as lib
from adventure_intelligence import highlight_media as hm
from adventure_intelligence import highlight_review as review
from adventure_intelligence import holdout
from adventure_intelligence import outing_roster as roster
from adventure_intelligence import owner_labels
from adventure_intelligence import run_records
from adventure_intelligence import scanned_recordings
from adventure_intelligence import site_collection as site
from adventure_intelligence import snorkel_animals as animals
from adventure_intelligence import value_pairs

FOLDER = "highlight-library-v1"
SEARCH = "highlight-search-v1"


def _read(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _write(path: Path, doc) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(doc if isinstance(doc, str) else json.dumps(doc, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def discovery(reports: Path) -> dict[str, dict]:
    """sha -> {file, sport, proxies: [(start, end, path)]}, as the review app finds them."""
    return scanned_recordings.scanned(reports)


def search_media(reports: Path) -> tuple[list[dict], dict[str, dict]]:
    """The latest search run's candidates and every stage B result (any model)."""
    home = Path(reports) / SEARCH
    pointer = _read(home / "latest.json")
    doc = _read(home / "runs" / pointer["run"] / "candidates.json") if pointer else None
    verified = {}
    for f in sorted((home / "verify").glob("*/*.json")) if (home / "verify").is_dir() else []:
        r = _read(f)
        if r and r.get("candidateId"):
            verified[r["candidateId"]] = r
    return (doc or {}).get("candidates", []), verified


def context(reports: Path, roster_doc: dict | None, disc: dict) -> dict[str, dict]:
    held = holdout.held_out(reports)
    activity = roster.activity_by_source(roster_doc) if roster_doc else {}
    outing = roster.outing_by_source(roster_doc) if roster_doc else {}
    tags = {}
    for o in (roster_doc or {}).get("outings", []):
        for row in o["sources"]:
            tags[row["sourceSha256"]] = row.get("tags") or []
    cat = scanned_recordings.catalog(Path(reports).parent)
    out = {}
    for sha in set(disc) | set(activity) | set(cat):
        file = (disc.get(sha) or {}).get("file") or (
            Path(cat[sha]["path"]).name if cat.get(sha, {}).get("path") else None)
        sport = activity.get(sha)
        if sport in (None, roster.UNLABELLED):
            sport = (disc.get(sha) or {}).get("sport")
        out[sha] = {"sport": sport, "outing": outing.get(sha), "file": file,
                    "day": holdout.day_of(file or ""), "heldOut": sha in held,
                    "tags": tags.get(sha, [])}
    return out


def cmd_build(args) -> dict:
    ledgers = Path(args.ledgers or Path(args.reports) / "owner-ledgers").expanduser()
    pairs = value_pairs.load(ledgers / "owner-pairs.jsonl")
    roster_file = ledgers / "roster.json"
    roster_doc = roster.validate(_read(roster_file)) if roster_file.is_file() else None
    evidence = (lib.grid_evidence(pairs) + lib.tap_evidence(pairs)
                + lib.boundary_evidence(owner_labels.load(args.reports, "boundary"))
                + lib.review_evidence(owner_labels.load(args.reports, "highlight")))
    if not args.owner_only:
        candidates, verified = search_media(args.reports)
        evidence += lib.proposal_evidence(candidates, verified)
    disc = discovery(args.reports)
    library = lib.build(evidence, context(args.reports, roster_doc, disc))
    library["inputs"] = {"pairsLedger": str(ledgers / "owner-pairs.jsonl"),
                         "pairsRows": len(pairs), "roster": roster_doc is not None}
    home = Path(args.reports) / FOLDER
    _write(home / "snapshots" / f'{library["evidenceSha256"][:12]}.json', library)
    _write(home / "library.json", library)
    top = lib.ranked(library, limit=10)
    return {"counts": library["counts"], "perOuting": library["perOuting"],
            "top": [_line(m) for m in top], "file": str(home / "library.json")}


def _line(m: dict) -> str:
    stars = f' ★{m["stars"]}' if m.get("stars") else ""
    what = f' [{", ".join(m["what"])}]' if m.get("what") else ""
    flag = " (conflict)" if m.get("conflict") else ""
    seq = m.get("sequence")
    part = f' [part {seq["index"]}/{seq["of"]}]' if seq else ""
    return (f'{m["tier"]}/{m.get("purpose")}{stars}{part} {m.get("sport")} {m.get("outing") or m.get("day")} '
            f'{m.get("file")} {m["startMs"] / 1000:.0f}-{m["endMs"] / 1000:.0f}s{what}{flag}')


def _library(reports: Path) -> dict:
    doc = _read(Path(reports) / FOLDER / "library.json")
    if not doc:
        raise ValueError("No library yet: run build first")
    return doc


def cmd_top(args) -> dict:
    library = _library(args.reports)
    show = (lambda m: f'{_line(m)} #{m["id"]}') if args.ids else _line
    if args.by_animal:
        best = animals.best_by_animal(library, sport=args.sport or "snorkeling",
                                      per_animal=args.limit,
                                      purposes=("highlight", "keep", "memory", "maybe"))
        return {animals.NAMES[a]: [show(m) for m in rows] for a, rows in best.items()}
    sports = [args.sport] if args.sport else sorted(library["counts"]["bySport"])
    return {s: [show(m) for m in lib.ranked(library, sport=s, limit=args.limit)] for s in sports}


def media_finder(reports: Path):
    disc = discovery(reports)
    candidates, _ = search_media(reports)
    clips = Path(reports) / SEARCH / "clips"
    cut = [(c["sourceSha256"], c["startMs"], c["endMs"], clips / f'{c["id"]}.mp4')
           for c in candidates if (clips / f'{c["id"]}.mp4').is_file()]

    def media_of(m: dict):
        sha, s, e = m["sourceSha256"], m["startMs"], m["endMs"]
        options = [(a, b, p) for a, b, p in (disc.get(sha) or {}).get("proxies", [])]
        options += [(a, b, p) for x, a, b, p in cut if x == sha]
        covering = [o for o in options if o[0] <= s and e <= o[1]]
        if covering:
            a, b, p = min(covering, key=lambda o: o[1] - o[0])
            return p, a, b
        partial = [o for o in options if o[0] < e and s < o[1]]
        if partial:            # shows what exists of the moment; the page plays that part
            a, b, p = max(partial, key=lambda o: min(o[1], e) - max(o[0], s))
            return p, a, b
        return None
    return media_of


def best_per_sport(library: dict, n: int, tiers: tuple[str, ...]) -> list[dict]:
    """The first n moments of each sport in library order (tier, then rating, then
    preferences), so a short page shows the best of every sport rather than one."""
    taken: dict[str, int] = {}
    out = []
    for m in library["moments"]:
        if m["tier"] not in tiers and not m["conflict"]:
            continue
        sport = m.get("sport") or "unknown"
        if taken.get(sport, 0) < n:
            taken[sport] = taken.get(sport, 0) + 1
            out.append(m)
    return out


class Clips:
    """A clip to watch for each moment: an existing review clip with enough context around
    it, else (with --trusted-source-root) a preview cut from the original, else whatever
    exists of it. Records why a moment has no clip."""

    def __init__(self, args, home: Path):
        self.find = media_finder(args.reports)
        self.originals = (hm.Originals(args.reports, args.trusted_source_root)
                          if getattr(args, "trusted_source_root", None) else None)
        self.pad = int(args.pad_s * 1000)
        self.more_pad = int(args.more_pad_s * 1000)
        self.folder = home / "clips"
        self.missing: dict[str, str] = {}
        self.before = self.count()

    def count(self) -> int:
        return len(list(self.folder.glob("*.mp4"))) if self.folder.is_dir() else 0

    def __call__(self, m: dict):
        found = self.find(m)
        more = m.get("wantMore") or {}
        before = self.more_pad if more.get("before") else self.pad
        after = self.more_pad if more.get("after") else self.pad
        if found and found[1] <= max(0, m["startMs"] - before) and m["endMs"] + after <= found[2]:
            return found                 # an existing clip already has context around it
        if self.originals is None:
            if found is None:
                self.missing[m["id"]] = ("no review clip covers this moment; pass "
                                         "--trusted-source-root to cut one from the original")
            return found
        try:
            return hm.preview(self.originals, m["sourceSha256"], m["startMs"], m["endMs"],
                              self.folder, pad_ms=before, after_ms=after)
        except (ValueError, OSError) as error:
            if found is None:
                self.missing[m["id"]] = str(error)
            print(f"[library] {m['id']} {m.get('file')}: {error}", file=sys.stderr)
            return found


def _publish(deck: dict, home: Path, clips: Clips) -> dict:
    # Keep each window inside what its clip actually covers.
    for item in deck["items"].values():
        item["startMs"] = max(item["startMs"], item["mediaStartMs"])
        item["endMs"] = min(item["endMs"], item["mediaEndMs"])
    out = home / "review" / deck["deck"]
    _write(out / "deck.json", deck)
    media = deck["media"]
    page = review.page(deck, out, lambda i: Path(media[i]) if i in media else None, clips.missing)
    _write(out / "index.html", page)
    return {"deck": deck["deck"], "withoutClip": sum(1 for i in deck["items"] if i not in media),
            "clipsCutFromOriginals": clips.count() - clips.before,
            "whyMissing": _causes(clips.missing.values()), "page": str(out / "index.html")}


def cmd_page(args) -> dict:
    library = _library(args.reports)
    tiers = tuple(args.tiers)
    if args.sport:
        library = {**library, "moments": [m for m in library["moments"]
                                          if m.get("sport") == args.sport]}
    if args.top:
        library = {**library, "moments": best_per_sport(library, args.top, tiers)}
    home = Path(args.reports) / FOLDER
    clips = Clips(args, home)
    deck = lib.deck(library, clips, tiers=tiers)
    result = _publish(deck, home, clips)
    return {"moments": len(deck["items"]), "byTier": deck["counts"], **result}


def cmd_animals(args) -> dict:
    """One page per sport, animal by animal: your best picks so far (optional to re-rate or
    re-trim) and the strongest clips you have not judged, so the best of each can be found."""
    library = _library(args.reports)
    candidates, results = search_media(args.reports)
    found = animals.hunt(library, candidates, results, sport=args.sport,
                         fresh_per_animal=args.per_animal, picks_per_animal=args.picks)
    home = Path(args.reports) / FOLDER
    clips = Clips(args, home)
    items, media, order = {}, {}, []
    for sec in found["sections"]:
        note = ("Your best so far first (rated already: answer only to change the rating or "
                "trim), then clips you have not judged where the verifier or the search "
                "guessed this animal. Guesses are often wrong: tick what you actually see.")
        rows = [(m, "pick") for m in sec["picks"]] + [(c, "fresh") for c in sec["fresh"]]
        for x, role in rows:
            key = f'{sec["animal"]}:{x["id"]}'
            if key in items:
                continue
            got = clips(x)
            hint = (f'your pick, {"★%g" % x["stars"] if x.get("stars") else "unrated"}'
                    if role == "pick" else
                    ('not judged yet; a ray: the search and verifier disagree on which'
                     if x["animal"] == "ray" else
                     f'not judged yet; {x["guessFrom"]} guess: {animals.NAMES[x["animal"]].lower()}'))
            items[key] = {
                "role": "animal_hunt", "kind": "owner_pick" if role == "pick" else "to_review",
                "sport": args.sport, "sourceSha256": x["sourceSha256"], "file": x.get("file"),
                "day": x.get("day"), "outing": x.get("outing"), "heldOut": bool(x.get("heldOut")),
                "startMs": x["startMs"], "endMs": x["endMs"], "peakMs": x.get("peakMs"),
                "mediaStartMs": got[1] if got else x["startMs"],
                "mediaEndMs": got[2] if got else x["endMs"],
                "searchTop": x.get("top"), "searchScore": x.get("score"),
                "verdict": x.get("verdict"), "verifierAnimal": None, "verifierModel": None,
                "section": sec["animal"], "sectionName": sec["name"], "sectionNote": note,
                "optional": role == "pick", "hint": hint, "showsModelGuess": role == "fresh",
                "ownerWhat": list(x.get("what") or []) if role == "pick" else []}
            if got:
                media[key] = str(got[0])
            if x["id"] in clips.missing:
                clips.missing[key] = clips.missing.pop(x["id"])
            order.append(key)
    deck_id = hashlib.sha256(json.dumps(order).encode()).hexdigest()[:12]
    deck = {"version": review.VERSION, "deck": deck_id, "order": order, "items": items,
            "media": media, "kind": "animal_hunt", "sport": args.sport,
            "title": f"{args.sport.title()}: the best of each animal",
            "intro": "One section per animal. Rate the new clips (5 stars = the best of that "
                     "animal), trim them to the moment, and tick every animal you see.",
            "counts": found["counts"], "library": library["evidenceSha256"][:12]}
    attached = attach_notes(deck, args)
    result = _publish(deck, home, clips)
    return {"sections": found["counts"], "described": attached, **result,
            **({} if attached == len(order) else
               {"next": "describe --max-calls N adds the model's description of each clip"})}


def attach_notes(deck: dict, args) -> int:
    """Put cached clip descriptions, where/when and the per-animal reference facts into an
    animals deck. Returns how many items have a description."""
    titles = _titles(getattr(args, "ledgers", None) or Path(args.reports) / "owner-ledgers")
    folder = notes.notes_folder(Path(args.reports) / FOLDER, args.model)
    places: dict[str, list[str]] = {}
    have = 0
    for item in deck["items"].values():
        item["where"] = notes.where_when(item, titles)
        t = titles.get(item.get("outing") or "") or {}
        places.setdefault(item.get("section"), []).extend(
            x for x in (t.get("title"), t.get("place"), t.get("trip")) if x)
        rec = _read(folder / f"{notes.key(item)}.json")
        if rec and rec.get("version") == notes.VERSION and rec.get("answer"):
            item["notes"] = {"key": rec["key"], "model": rec["model"], "answer": rec["answer"]}
            have += 1
    deck["facts"] = {sec: {**notes.FACTS[sec], "regional": notes.regional(sec, " ".join(p))}
                     for sec, p in places.items() if sec in notes.FACTS}
    return have


def _latest_animals_deck(reports: Path, deck_id: str | None) -> Path:
    base = Path(reports) / FOLDER / "review"
    if deck_id:
        return base / deck_id / "deck.json"
    decks = [p for p in base.glob("*/deck.json") if (_read(p) or {}).get("kind") == "animal_hunt"]
    if not decks:
        raise ValueError("no animals page yet: run `animals` first")
    return max(decks, key=lambda p: p.stat().st_mtime)


def cmd_describe(args, transport=None) -> dict:
    """Ask a local vision model to describe each clip on an animals page (animal, behaviour,
    apparent size and life stage, setting), cache it, and redraw the same page, so answers
    already given there stay. Bounded by --max-calls; resumable."""
    from adventure_intelligence import highlight_verify as hv
    from adventure_intelligence import run_lock
    from adventure_intelligence.panel_frames import sample_frames, video_span
    deck_file = _latest_animals_deck(args.reports, args.deck)
    deck = _read(deck_file)
    folder = notes.notes_folder(Path(args.reports) / FOLDER, args.model)
    folder.mkdir(parents=True, exist_ok=True)
    asked = failed = 0
    seen: set[str] = set()
    with run_lock.exclusive() if transport is None else nullcontext():
        for item_id in deck["order"]:
            item = deck["items"][item_id]
            k = notes.key(item)
            if k in seen or (_read(folder / f"{k}.json") or {}).get("answer"):
                continue
            seen.add(k)
            if args.max_calls is not None and asked >= args.max_calls:
                break
            clip = deck["media"].get(item_id)
            if not clip:
                failed += 1
                continue
            try:
                length = item["endMs"] - item["startMs"]
                offset = item["startMs"] - item["mediaStartMs"]
                span = video_span(Path(clip))
                if span is not None:
                    length = max(500, min(length, span - offset))
                peak = item.get("peakMs") or (item["startMs"] + item["endMs"]) // 2
                # Spread across the clip, a little denser around its peak.
                stamps = hv.frame_plan(length, min(max(0, peak - item["startMs"]), length - 1),
                                       core_ms=max(3000, length // 3), n=notes.FRAMES)
                images = sample_frames(Path(clip), [offset + t for t in stamps])
            except (ValueError, OSError) as error:
                failed += 1
                print(f"[library] {item_id}: {error}", file=sys.stderr)
                continue
            said = [w for w in item.get("ownerWhat") or [] if w in animals.ANIMALS]
            print(f"[library] describing {item_id} {item.get('file')}", file=sys.stderr)
            rec = notes.ask(item, images, stamps, length, model=args.model, owner_said=said,
                            transport=transport, timeout=args.timeout)
            tmp = folder / f"{k}.json.tmp"
            tmp.write_text(json.dumps(rec, indent=2), encoding="utf-8")
            tmp.replace(folder / f"{k}.json")
            asked += 1
    have = attach_notes(deck, args)
    out = deck_file.parent
    _write(deck_file, deck)
    media = deck["media"]
    _write(out / "index.html", review.page(deck, out, lambda i: Path(media[i]) if i in media
                                           else None))
    left = len({notes.key(i) for i in deck["items"].values()}) - len(
        {i["notes"]["key"] for i in deck["items"].values() if i.get("notes")})
    return {"deck": deck["deck"], "asked": asked, "failed": failed, "described": have,
            "stillWithout": left, "page": str(out / "index.html")}


def cmd_adjust(args) -> dict:
    """Move a kept moment's start or end by a few seconds, as your own trim (a new owner
    label; earlier labels and exports stay)."""
    library = _library(args.reports)
    owner = [m for m in library["moments"] if m["tier"] in animals.OWNER_TIERS]
    if args.moment:
        hits = [m for m in owner if m["id"].startswith(args.moment)]
    else:
        at = int(args.at * 1000)
        hits = [m for m in owner if (m.get("file") or "") == args.file
                and m["startMs"] <= at < max(m["endMs"], m["startMs"] + 1)]
    if len(hits) != 1:
        raise ValueError(f"{len(hits)} kept moments match; give --moment <id> from `top --ids`"
                         + "".join(f"\n  {_line(m)} #{m['id']}" for m in hits[:8]))
    m = hits[0]
    start = max(0, m["startMs"] + round(args.start_s * 1000))
    end = m["endMs"] + round(args.end_s * 1000)
    if end - start < 500:
        raise ValueError("that leaves less than half a second")
    stars = round(m["stars"]) if m.get("stars") else (5 if m["tier"] == "owner_best" else None)
    item = {"item": f'adjust:{m["id"]}', "sourceSha256": m["sourceSha256"],
            "startMs": m["startMs"], "endMs": m["endMs"], "sport": m.get("sport"),
            "decision": "maybe" if m["tier"] == "owner_maybe" else "keep",
            "what": m.get("what") or [], "bestStartMs": start, "bestEndMs": end,
            "trimSides": "both", "moreBefore": False, "moreAfter": False, "stars": stars,
            "note": f"adjusted: start {args.start_s:+g} s, end {args.end_s:+g} s"}
    raw = json.dumps(item, sort_keys=True).encode()
    result = owner_labels.append(args.reports, "highlight", deck="adjust",
                                 answers_sha256=hashlib.sha256(raw).hexdigest(), items=[item])
    return {**result, "moment": _line(m), "from": [m["startMs"], m["endMs"]], "to": [start, end],
            "next": "build, then export: the new window is cut as a new moment"}


def _said(e: dict) -> str:
    return f'{e["judgment"]} on {e["source"]} {e["ref"]} ({e["startMs"] / 1000:.0f}-{e["endMs"] / 1000:.0f}s)'


def cmd_conflicts(args) -> dict:
    """Moments you have both kept and skipped, with every answer you gave, best first. Export
    leaves them out until you settle them."""
    library = _library(args.reports)
    rows = [m for m in library["moments"] if m.get("conflict")]
    return {"conflicts": len(rows), "moments": [
        {"moment": f'{_line(m)} #{m["id"]}',
         "youSaid": [_said(e) for e in m["evidence"] if e["judgment"] in ("best", "keep", "maybe", "skip")],
         **({"notes": m["notes"]} if m.get("notes") else {}),
         "settle": f'settle --reports "$R" --moment {m["id"]} --decision keep|skip'}
        for m in rows],
        **({"next": "settle each, then build"} if rows else {})}


def cmd_settle(args) -> dict:
    """Your final word on a moment: keep sets aside its skips, skip sets aside its keeps
    (a new owner label; nothing earlier is deleted)."""
    library = _library(args.reports)
    hits = [m for m in library["moments"] + library.get("excluded", [])
            if m["id"].startswith(args.moment)]
    if len(hits) != 1:
        raise ValueError(f"{len(hits)} moments match {args.moment}; give more of the id "
                         "from `conflicts` or `top --ids`")
    m = hits[0]
    # No rating unless given: the moment's ratings already count, and repeating them (or the
    # ratings of the answers this sets aside) would weigh them twice.
    stars = args.stars if args.decision != "skip" else None
    item = {"item": f'settle:{m["id"]}', "sourceSha256": m["sourceSha256"],
            "startMs": m["startMs"], "endMs": m["endMs"], "sport": m.get("sport"),
            "decision": args.decision, "what": m.get("what") or [],
            "bestStartMs": m["startMs"] if args.decision != "skip" else None,
            "bestEndMs": m["endMs"] if args.decision != "skip" else None,
            "trimSides": "both" if args.decision != "skip" else None,
            "moreBefore": False, "moreAfter": False, "stars": stars,
            "note": args.note or "", "settles": True}
    raw = json.dumps(item, sort_keys=True).encode()
    result = owner_labels.append(args.reports, "highlight", deck="settle",
                                 answers_sha256=hashlib.sha256(raw).hexdigest(), items=[item])
    return {**result, "moment": _line(m) if "tier" in m else m["id"], "decision": args.decision,
            "next": "build"}


def _causes(errors) -> dict:
    """Error messages counted by cause, without file names."""
    out: dict[str, int] = {}
    for e in errors:
        key = next((c for c in ("not under --trusted-source-root", "not found",
                                "changed since it was hashed", "neither a discovery pass",
                                "ffmpeg failed", "extraction failed") if c in e), e[:80])
        out[key] = out.get(key, 0) + 1
    return out


def _selected(library: dict, args) -> list[dict]:
    rows = []
    for m in library["moments"]:
        if m["tier"] not in args.tiers or (m["conflict"] and not args.include_conflicts):
            continue
        if args.min_stars and (m.get("stars") or 0) < args.min_stars and m["tier"] != "owner_best":
            continue
        if "bad_footage" in (m.get("what") or []):
            continue
        if args.purpose and m.get("purpose") not in args.purpose:
            continue
        if getattr(args, "sport", None) and m.get("sport") != args.sport:
            continue
        rows.append(m)
    return rows[:args.limit] if args.limit else rows


def with_more(m: dict, more_ms: int) -> dict:
    """The window to cut: the moment's own, widened by more_ms on each side the owner asked
    "show more" for. An exact owner trim wins over "show more"; the library's window (and so
    the moment id) never changes, only the cut does."""
    want = m.get("wantMore") or {}
    if m.get("windowBasis") == "owner_trim" or more_ms <= 0 or not (
            want.get("before") or want.get("after")):
        return m
    start = max(0, m["startMs"] - (more_ms if want.get("before") else 0))
    end = m["endMs"] + (more_ms if want.get("after") else 0)
    return {**m, "startMs": start, "endMs": end,
            "windowBasis": f'{m.get("windowBasis")}+more', "libraryWindow": [m["startMs"], m["endMs"]]}


def cmd_export(args) -> dict:
    library = _library(args.reports)
    more_ms = int(args.more_s * 1000)
    chosen = [with_more(m, more_ms) for m in _selected(library, args)]
    home = Path(args.reports) / FOLDER / "exports"
    if args.dry_run:
        return {"wouldExport": len(chosen), "seconds": round(sum(
            (m["endMs"] - m["startMs"]) / 1000 for m in chosen), 1),
                "moments": [_line(m) for m in chosen]}
    originals = hm.Originals(args.reports, args.trusted_source_root)
    profile = hm.Profile(preset=args.preset)
    done, reused, failed = [], 0, {}
    for n, m in enumerate(chosen, 1):
        try:
            record = hm.export_moment(originals.path(m["sourceSha256"]), m, home / m["id"], profile)
        except (ValueError, OSError) as error:
            failed[m["id"]] = str(error)
            print(f"[library] {n}/{len(chosen)} {m['id']} {m.get('file')}: {error}", file=sys.stderr)
            continue
        reused += record["reused"]
        done.append(m["id"])
        print(f"[library] {n}/{len(chosen)} {'kept' if record['reused'] else 'cut'} "
              f"{_line(m)}", file=sys.stderr)
    seq_done = []
    if args.sequences:
        by_id = {m["id"]: m for m in library["moments"]}
        chosen_ids = {m["id"] for m in chosen}
        for seq in library.get("sequences") or []:
            if not chosen_ids & set(seq["members"]):
                continue
            members = [by_id[i] for i in seq["members"] if i in by_id]
            try:
                parts = [(originals.path(m["sourceSha256"]), m) for m in members]
                record = hm.export_sequence(parts, home / f'seq-{seq["id"]}', seq["id"], profile)
            except (ValueError, OSError) as error:
                failed[f'seq-{seq["id"]}'] = str(error)
                print(f"[library] sequence {seq['id']}: {error}", file=sys.stderr)
                continue
            seq_done.append(seq["id"])
            print(f"[library] {'kept' if record['reused'] else 'cut'} sequence {seq['id']} "
                  f"({len(members)} parts)", file=sys.stderr)
    index = _read(home / "index.json") or {"version": hm.EXPORT_VERSION, "exports": {}}
    for m in chosen:
        if m["id"] in done:
            index["exports"][m["id"]] = {k: m.get(k) for k in (
                "sourceSha256", "startMs", "endMs", "windowBasis", "libraryWindow", "tier",
                "stars", "what", "sport", "outing", "day", "file") if k in m}
    _write(home / "index.json", index)
    return {"exported": len(done) - reused, "reused": reused, "sequences": len(seq_done),
            "failed": len(failed),
            "whyFailed": _causes(failed.values()), "folder": str(home)}


# ---------------------------------------------------------------- showcase

def _titles(ledgers: Path | None) -> dict[str, dict]:
    """outing -> {title, place, trip} from the roster, when there is one."""
    roster_file = Path(ledgers).expanduser() / "roster.json" if ledgers else None
    doc = _read(roster_file) if roster_file and roster_file.is_file() else None
    if not doc:
        return {}
    trips = doc.get("trips") or {}
    out = {}
    for o in doc.get("outings", []):
        trip = trips.get(o.get("trip")) or {}
        out[o["outing"]] = {"title": o.get("title"), "place": o.get("place") or trip.get("place"),
                            "trip": trip.get("title") or None}
    return out


SPORT_NAMES = {"ski": "Skiing", "snorkeling": "Snorkeling", "kayak": "Kayaking",
               "bike": "Mountain biking", "hike": "Hiking", "surf": "Surfing"}


def _describe(m: dict, titles: dict) -> dict:
    t = titles.get(m.get("outing") or "") or {}
    sport = SPORT_NAMES.get(m.get("sport") or "", (m.get("sport") or "Adventure").title())
    seen = [w.replace("_", " ") for w in m.get("what") or []
            if w not in ("nothing_special", "bad_footage", "lift_or_line")]
    title = t.get("title") or (seen[0].capitalize() if seen else sport)
    where = ", ".join(x for x in (t.get("place"), t.get("trip")) if x)
    return {"title": title, "sport": m.get("sport"), "sportName": sport, "where": where or None,
            "date": m.get("day"), "tags": seen}


CONFIRMED_FIELDS = ("animal", "count", "behaviour", "behaviourNote", "lifeStage", "setting",
                    "description")


def _confirmed(m: dict, reports: Path) -> dict | None:
    """A model's description of this moment, only when the owner marked it right. Partly
    right or wrong descriptions never leave Klip. Carries the model and cache key so the site
    can say who wrote it and who checked it."""
    check = m.get("descriptionCheck") or {}
    if check.get("check") != "right" or not check.get("key") or not check.get("model"):
        return None
    rec = _read(notes.notes_folder(reports / FOLDER, check["model"]) / f'{check["key"]}.json')
    if not rec or rec.get("key") != check["key"] or not rec.get("answer"):
        return None
    answer = rec["answer"]
    return {**{k: answer[k] for k in CONFIRMED_FIELDS if answer.get(k) not in (None, "")},
            "model": check["model"], "key": check["key"], "checkedBy": "owner"}


def _owner_rows(library: dict, args) -> list[dict]:
    rows = []
    for m in library["moments"]:
        if m["tier"] not in ("owner_best", "owner_keep") or m["conflict"]:
            continue
        if m.get("purpose") not in args.purpose:
            continue
        if args.sport and m.get("sport") != args.sport:
            continue
        if args.min_stars and (m.get("stars") or 0) < args.min_stars and m["tier"] != "owner_best":
            continue
        rows.append(m)
    return rows


def cmd_showcase(args) -> dict:
    """One card per highlight, playing the owner's exact trim. With --sequences, a highlight
    that is part of a linked sequence gets one card for the whole sequence: it still plays the
    trimmed highlight, with "full sequence" to watch the parts together (the run-up, the rest
    of the line). Only if the highlight itself was never exported does the card play the
    sequence."""
    library = _library(args.reports)
    exports = Path(args.reports) / FOLDER / "exports"
    out = Path(args.out).expanduser() if args.out else Path(args.reports) / FOLDER / "showcase"
    titles = _titles(args.ledgers or Path(args.reports) / "owner-ledgers")
    seqs = {s["id"]: s for s in library.get("sequences") or []} if args.sequences else {}
    if args.purpose is None:
        args.purpose = ["highlight", "keep"] if args.by_animal else ["highlight"]
    if args.by_animal:
        best = animals.best_by_animal(library, sport=args.sport or "snorkeling",
                                      per_animal=args.per_animal, purposes=tuple(args.purpose),
                                      min_stars=args.min_stars)
        candidates = [(m, a) for a, rows in best.items() for m in rows]
    else:
        candidates = [(m, None) for m in _owner_rows(library, args)]
    taken: dict[str, int] = {}
    rows, stale, shown_seqs = [], [], set()
    for m, animal in candidates:
        seq = m.get("sequence") if (m.get("sequence") or {}).get("id") in seqs else None
        if seq and (seq["id"], animal) in shown_seqs:
            continue                     # the sequence already has a card (in this section)
        own = _read(exports / m["id"] / "export.json")
        whole = _read(exports / f'seq-{seq["id"]}' / "export.json") if seq else None
        if not own and not whole:
            stale.append(m["id"])
            continue
        sport = m.get("sport") or "unknown"
        if args.per_sport and taken.get(sport, 0) >= args.per_sport:
            continue
        taken[sport] = taken.get(sport, 0) + 1
        if seq:
            shown_seqs.add((seq["id"], animal))
        rows.append((m, own, whole, seq, animal))
        if args.limit and not args.by_animal and len(rows) >= args.limit:
            break
    media = out / "media"
    media.mkdir(parents=True, exist_ok=True)
    base = (args.base_url.rstrip("/") + "/") if args.base_url else "media/"

    def copy(record: dict, folder: Path, name: str) -> None:
        for src, dest in (("web.mp4", f"{name}.mp4"), ("poster.jpg", f"{name}.jpg")):
            target, info = media / dest, record["files"][src]
            if not (target.is_file() and target.stat().st_size == info["bytes"]
                    and hm.file_sha256(target) == info["sha256"]):
                shutil.copyfile(folder / src, target)

    items = []
    for rank, (m, own, whole, seq, animal) in enumerate(rows, 1):
        seq_name = f'seq-{seq["id"]}' if seq else None
        name = m["id"] if own else seq_name
        record = own or whole
        copy(record, exports / name, name)
        web = record["files"]["web.mp4"]
        item = {"id": name, "rank": rank, **_describe(m, titles),
                "stars": m.get("stars"), "tier": m["tier"].removeprefix("owner_"),
                "durationS": round(web.get("durationS") or (m["endMs"] - m["startMs"]) / 1000, 1),
                "width": web.get("width"), "height": web.get("height"),
                "video": base + f"{name}.mp4", "poster": base + f"{name}.jpg",
                **({"animal": animal, "animalName": animals.NAMES[animal]} if animal else {}),
                **({"note": m["notes"][-1]} if args.include_notes and m.get("notes") else {})}
        seen = _confirmed(m, Path(args.reports))
        if seen:
            item["seen"] = seen
        if own and whole:
            copy(whole, exports / seq_name, seq_name)
            item["sequence"] = {"video": base + f"{seq_name}.mp4", "parts": seq["of"],
                                "durationS": round(whole["files"]["web.mp4"].get("durationS") or 0, 1)}
        elif whole:
            item["parts"] = seq["of"]
        items.append(item)
    doc = {"version": "klip-highlight-showcase-v1", "count": len(items), "highlights": items}
    _write(out / "highlights.json", doc)
    # The local page always plays the copies next to it, wherever the site will serve them.
    local = [{**it, "video": f'media/{it["id"]}.mp4', "poster": f'media/{it["id"]}.jpg',
              **({"sequence": {**it["sequence"], "video": "media/" + it["sequence"]["video"]
                               .rsplit("/", 1)[-1]}} if it.get("sequence") else {})}
             for it in items]
    _write(out / "index.html", showcase_page(local))
    return {"highlights": len(items), "bySport": taken,
            "withFullSequence": sum(1 for it in items if it.get("sequence")),
            **({"byAnimal": dict(Counter(r[4] for r in rows))} if args.by_animal else {}),
            "keptButNotExported": len(stale), "folder": str(out),
            "page": str(out / "index.html"),
            "next": "run export first for kept moments without files" if stale else None}


def _dur(seconds: float) -> str:
    if seconds < 10:
        return f"{seconds:.1f} s"
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}" if seconds >= 60 else f"{seconds:.0f} s"


def showcase_page(items: list[dict]) -> str:
    def h(x) -> str:
        return html.escape(str(x if x is not None else ""))
    cards = []
    section = None
    for it in items:
        if it.get("animal") and it["animal"] != section:
            section = it["animal"]
            if cards:
                cards.append("</main>")
            cards.append(f'<h2 class="animal">{h(it["animalName"])}</h2><main class="grid">')
        sub = " · ".join(h(x) for x in (it["sportName"], it.get("where"), it.get("date")) if x)
        tags = "".join(f"<li>{h(t)}</li>" for t in it.get("tags") or [])
        cards.append(
            f'<figure class="card" data-id="{h(it["id"])}">'
            f'<button class="thumb" aria-label="Play {h(it["title"])}">'
            f'<video muted loop playsinline preload="none" poster="{h(it["poster"])}" '
            f'src="{h(it["video"])}"></video><span class="dur">{_dur(it["durationS"])}</span></button>'
            f'<figcaption><strong>{h(it["title"])}</strong><span>{sub}</span>'
            + (f'<button class="seqbtn" data-src="{h(it["sequence"]["video"])}">'
               f'Full sequence \u00b7 {it["sequence"]["parts"]} parts \u00b7 '
               f'{_dur(it["sequence"]["durationS"])}</button>' if it.get("sequence") else "")
            + f'<ul class="tags">{tags}</ul></figcaption></figure>')
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            "<title>Highlights</title><style>" + _SHOWCASE_CSS + "</style></head><body>"
            "<header><h1>Highlights</h1><p>" + str(len(items))
            + (" moment" if len(items) == 1 else " moments") + "</p></header>"
            + ("<main class=\"grid\">" if not (items and items[0].get("animal")) else "")
            + "".join(cards) + "</main>"
            "<dialog id=\"player\"><video controls playsinline></video>"
            "<button id=\"close\" aria-label=\"Close\">\u00d7</button></dialog>"
            "<script>" + _SHOWCASE_JS + "</script></body></html>")


_SHOWCASE_CSS = """
:root{color-scheme:dark}
body{margin:0;background:#050506;color:#ececf0;font:15px/1.45 system-ui,sans-serif}
header{padding:28px 24px 8px;max-width:1400px;margin:0 auto}
h1{margin:0;font-size:28px;letter-spacing:.02em} header p{margin:4px 0 0;color:#8d8d96}
h2.animal{max-width:1400px;margin:28px auto 0;padding:0 24px;font-size:22px}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(340px,1fr));gap:18px;
  padding:16px 24px 48px;max-width:1400px;margin:0 auto}
.card{margin:0;background:#111114;border-radius:12px;overflow:hidden;border:1px solid #1f1f24}
.thumb{all:unset;display:block;width:100%;position:relative;cursor:pointer;aspect-ratio:16/9;background:#000}
.thumb video{width:100%;height:100%;object-fit:cover;display:block}
.thumb:focus-visible{outline:3px solid #4b7bd1}
.dur{position:absolute;right:8px;bottom:8px;background:#000a;padding:1px 6px;border-radius:4px;font-size:12px}
figcaption{padding:10px 12px 12px;display:flex;flex-direction:column;gap:2px}
figcaption span{color:#8d8d96;font-size:13px}
.seqbtn{align-self:flex-start;margin-top:6px;font:inherit;font-size:13px;color:#e8e8e8;
  background:#1d1d22;border:1px solid #33333a;border-radius:6px;padding:3px 10px;cursor:pointer}
.seqbtn:hover{background:#2a2a31}
.tags{list-style:none;margin:6px 0 0;padding:0;display:flex;flex-wrap:wrap;gap:6px}
.tags li{font-size:12px;background:#1d1d22;border-radius:999px;padding:1px 8px;color:#c4c4cc}
dialog{padding:0;border:0;background:#000;max-width:min(96vw,1600px);width:96vw}
dialog::backdrop{background:#000e} dialog video{width:100%;max-height:90vh;display:block}
#close{position:absolute;top:6px;right:10px;background:#000a;color:#fff;border:0;font-size:28px;
  cursor:pointer;border-radius:6px;padding:0 10px}
"""

_SHOWCASE_JS = """
const dlg = document.getElementById('player'), big = dlg.querySelector('video');
document.querySelectorAll('.card').forEach(card => {
  const v = card.querySelector('video'), b = card.querySelector('.thumb');
  b.addEventListener('mouseenter', () => { v.play().catch(() => {}); });
  b.addEventListener('mouseleave', () => { v.pause(); v.currentTime = 0; });
  b.addEventListener('click', () => {
    v.pause(); big.src = v.getAttribute('src'); big.poster = v.getAttribute('poster');
    dlg.showModal(); big.play().catch(() => {});
  });
});
document.querySelectorAll('.seqbtn').forEach(b => b.addEventListener('click', () => {
  big.src = b.dataset.src; big.removeAttribute('poster'); dlg.showModal(); big.play().catch(() => {});
}));
const shut = () => { big.pause(); big.removeAttribute('src'); big.load(); dlg.close(); };
document.getElementById('close').addEventListener('click', shut);
dlg.addEventListener('cancel', e => { e.preventDefault(); shut(); });
dlg.addEventListener('click', e => { if (e.target === dlg) shut(); });
"""


def cmd_import(args) -> dict:
    raw = Path(args.answers).expanduser().read_bytes()
    answers = json.loads(raw)
    deck = _read(Path(args.reports) / FOLDER / "review" / str(answers.get("deck")) / "deck.json")
    if not deck:
        raise ValueError(f"No library page {answers.get('deck')}: were these answers from the "
                         "highlights review page instead? Use klip_highlight_search.py import-answers")
    return review.import_answers(args.reports, deck, answers, raw)


# ---------------------------------------------------------------- compilation reel

def _export_file(exports: Path, name: str, which: str) -> dict | None:
    """An export's file, only if it is still the file that was recorded."""
    record = _read(exports / name / "export.json")
    info = (record or {}).get("files", {}).get(f"{which}.mp4")
    path = exports / name / f"{which}.mp4"
    if not info or not path.is_file() or path.stat().st_size != info["bytes"]:
        return None
    return {"path": str(path), "sha256": info["sha256"],
            "durationS": info.get("durationS")}


def _when(m: dict) -> tuple:
    return (m.get("day") or "", lib.clock_ms(m.get("file")) or 0, m["startMs"])


def _reel_plan(library: dict, args) -> tuple[list[dict], list[str]]:
    """Reel entries in order, and the kept moments that have no export yet."""
    exports = Path(args.reports) / FOLDER / "exports"
    titles = _titles(args.ledgers or Path(args.reports) / "owner-ledgers")
    seqs = {s["id"]: s for s in library.get("sequences") or []} if args.sequences else {}
    by_id = {m["id"]: m for m in library["moments"]}
    rows = [m for m in _owner_rows(library, args) if "bad_footage" not in (m.get("what") or [])]
    if args.falls:
        # The falls reel: every kept fall, whatever its rating, with friends; a fall inside a
        # linked sequence plays with the line before it. Private: never fed to the website.
        rows = [m for m in rows if site.is_fall(m)]
    else:
        rows, _ = site.public(rows, include_falls=args.include_crashes,
                              include_friends=args.include_friends)
    if args.order == "time":
        rows.sort(key=_when)
    else:
        rows.sort(key=lambda m: -lib.score(m))
    plan, missing, used_seqs = [], [], set()
    for m in rows:
        seq = (m.get("sequence") or {}).get("id")
        if seq in used_seqs:
            continue                            # its sequence is already in the reel
        allowed = seq in seqs and (args.falls or site.sequence_is_public(
            seqs[seq], by_id, include_falls=args.include_crashes,
            include_friends=args.include_friends))
        # In the highlight reel a sequence plays whole only if none of its parts is a fall
        # (or a friend moment): otherwise its other parts play on their own trims.
        whole = _export_file(exports, f"seq-{seq}", args.source) if allowed else None
        clip = whole or _export_file(exports, m["id"], args.source)
        if not clip:
            missing.append(m["id"])
            continue
        if whole:
            used_seqs.add(seq)
        d = _describe(m, titles)
        t = titles.get(m.get("outing") or "") or {}
        group = t.get("title") or f'{d["sportName"]}, {m.get("day") or "undated"}'
        if d["where"]:
            group = f'{group} ({d["where"]})'
        plan.append({**clip, "group": group if args.order == "time" else d["sportName"],
                     "momentId": m["id"], "sequence": seq if whole else None,
                     "day": m.get("day"), "outing": m.get("outing"), "stars": m.get("stars"),
                     "tier": m["tier"].removeprefix("owner_"), "tags": d["tags"],
                     "reelKind": "falls" if args.falls else "highlights",
                     "line": _line(m)})
        if args.limit and len(plan) >= args.limit:
            break
    return plan, missing


def cmd_reel(args) -> dict:
    """Every exported highlight of a sport joined into one video. In time order (the
    default) a chapter starts at each new outing, so each ski day reads as its own part;
    a linked sequence plays once, whole, when none of its parts is a fall.

    Falls (a ticked crash) never go in the highlight reel, and neither do moments with a
    friend in them: that reel can lead the public ski page. `--falls` makes the other reel:
    every kept fall of the sport, whatever its rating, with the line before it when the two
    are linked. It is written to falls-reels/, apart from the reels the website may use."""
    if args.purpose is None:
        args.purpose = ["highlight", "keep", "memory"] if args.falls else ["highlight"]
    library = _library(args.reports)
    plan, missing = _reel_plan(library, args)
    seconds = round(sum(c.get("durationS") or 0 for c in plan), 1)
    days = Counter(c["group"] for c in plan)
    summary = {"kind": "falls" if args.falls else "highlights",
               "clips": len(plan), "seconds": seconds, "chapters": dict(days),
               "keptButNotExported": len(missing),
               "next": (f"run export --purpose {' '.join(args.purpose)} --sequences first: "
                        f"{len(missing)} kept moments have no exported file")
               if missing else None}
    if args.dry_run or not plan:
        return {**summary, "order": [c["line"] for c in plan],
                **({"stopped": "nothing exported to put in a reel"} if not plan else {})}
    profile = hm.ReelProfile(width=args.width, height=args.height, fps=args.fps,
                             fade_s=args.fade_s, preset=args.preset, source=args.source)
    default = "falls-reels" if args.falls else "reels"
    out = Path(args.out).expanduser() if args.out else Path(args.reports) / FOLDER / default
    print(f"[library] {'falls ' if args.falls else ''}reel: {len(plan)} clips, {seconds:.0f} s, {len(days)} chapters",
          file=sys.stderr)
    record = hm.compile_reel([{k: v for k, v in c.items() if k != "line"} for c in plan],
                             out, profile)
    folder = out / record["id"]
    return {**summary, "kind": "falls" if args.falls else "highlights",
            "reused": record["reused"], "seconds": record["durationS"],
            "chapters": [f'{c["startMs"] // 60000}:{c["startMs"] // 1000 % 60:02d} {c["title"]}'
                         for c in record["chapters"]],
            "reel": str(folder / "reel.mp4"), "record": str(folder / "reel.json")}


# ---------------------------------------------------------------- site collection

def _poster_from(video: Path, dest: Path, at_s: float) -> None:
    job = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin",
                          "-ss", f"{at_s:.2f}", "-i", str(video), "-frames:v", "1",
                          "-map_metadata", "-1", "-vf", "scale='min(1280,iw)':-2", "-q:v", "3",
                          "-y", str(dest)], capture_output=True, timeout=120, check=False)
    if job.returncode != 0 or not dest.is_file():
        raise ValueError(f"poster failed: {job.stderr.decode(errors='replace')[-200:]}")


def cmd_collection(args) -> dict:
    """The website's view of one sport: every kept moment in the categories you ticked.
    Falls and moments with a friend in them are held back (counted in heldBack) unless
    --include-falls / --include-friends; the private label snapshot keeps them all."""
    library = _library(args.reports)
    reports = Path(args.reports)
    exports = reports / FOLDER / "exports"
    titles = _titles(args.ledgers or reports / "owner-ledgers")
    tax = site.taxonomy(review.what_for(args.sport))
    labelled = site.select(library, sport=args.sport, purposes=tuple(args.purpose))
    # The snapshot keeps every label, falls and friends included: it stays private.
    snap = site.snapshot(labelled, tax, sport=args.sport, library_version=library.get("version"))
    rows, held_back = site.public(labelled, include_falls=args.include_falls,
                                  include_friends=args.include_friends)
    by_id = {m["id"]: m for m in library["moments"]}
    snap_file = None if args.dry_run else site.write_snapshot(
        reports / FOLDER / "label-snapshots", snap)
    out = Path(args.out).expanduser() if args.out else reports / FOLDER / "site" / args.sport
    media = out / "media"
    seqs = {s["id"]: s for s in library.get("sequences") or []}
    clips, missing, outings = [], [], {}
    for rank, m in enumerate(rows, 1):
        own = _export_file(exports, m["id"], "web")
        if not own:
            missing.append(m["id"])
            continue
        labels, failure = site.labels_of(m, tax)
        seq_id = (m.get("sequence") or {}).get("id")
        whole = (_export_file(exports, f"seq-{seq_id}", "web")
                 if seq_id in seqs and site.sequence_is_public(
                     seqs[seq_id], by_id, include_falls=args.include_falls,
                     include_friends=args.include_friends) else None)
        record = _read(exports / m["id"] / "export.json") or {}
        web = record.get("files", {}).get("web.mp4", {})
        t = titles.get(m.get("outing") or "") or {}
        clip = {"id": m["id"], "rank": rank, "sport": args.sport,
                "outing": m.get("outing"), "date": m.get("day"),
                "title": t.get("title"), "place": t.get("place"), "trip": t.get("trip"),
                "stars": m.get("stars"), "best": m["tier"] == "owner_best",
                "purpose": m.get("purpose"), "labels": labels, "failure": failure,
                "labelSource": "owner",
                "durationS": round(own["durationS"] or (m["endMs"] - m["startMs"]) / 1000, 2),
                "width": web.get("width"), "height": web.get("height"),
                "video": f'media/{m["id"]}.mp4', "poster": f'media/{m["id"]}.jpg',
                **({"sequence": {"id": seq_id, "parts": len(seqs[seq_id]["members"]),
                                 "index": m["sequence"]["index"],
                                 "video": f"media/seq-{seq_id}.mp4",
                                 "durationS": whole["durationS"]}} if whole else {}),
                **({"seen": c} if (c := _confirmed(m, reports)) else {}),
                **({"note": m["notes"][-1]} if args.include_notes and m.get("notes") else {})}
        clips.append((clip, own, whole, seq_id))
        if m.get("outing"):
            o = outings.setdefault(m["outing"], {"id": m["outing"], "title": t.get("title"),
                                                 "place": t.get("place"), "trip": t.get("trip"),
                                                 "date": m.get("day"), "clips": 0})
            o["clips"] += 1
            o["date"] = min(filter(None, (o["date"], m.get("day"))), default=None)
    reel = None
    if args.reel:
        reel_dir = Path(args.reel).expanduser()
        rec = _read(reel_dir / "reel.json")
        if not rec or not (reel_dir / "reel.mp4").is_file():
            raise ValueError(f"no reel at {reel_dir}: run reel first and pass its folder")
        for c in rec.get("clips") or []:
            parts = (seqs.get(c.get("sequence")) or {}).get("members") or [c.get("momentId")]
            for mid in parts:
                m = by_id.get(mid) or {}
                if c.get("reelKind") == "falls" or (site.is_fall(m) and not args.include_falls) \
                        or (site.is_private(m) and not args.include_friends):
                    raise ValueError(f"the reel at {reel_dir} contains a fall or a friend "
                                     "moment; make the highlight reel with `reel` (not "
                                     "--falls) for the website")
        reel = {"video": "media/reel.mp4", "poster": "media/reel.jpg",
                "durationS": rec["durationS"], "width": rec["file"].get("width"),
                "height": rec["file"].get("height"),
                "chapters": [{"startS": round(c["startMs"] / 1000, 2), "title": c["title"]}
                             for c in rec["chapters"]]}
    summary = {"clips": len(clips), "failures": sum(c[0]["failure"] for c in clips),
               "heldBack": held_back,
               "byCategory": dict(Counter(lab for c in clips for lab in c[0]["labels"])),
               "uncategorised": sum(1 for c in clips if not c[0]["labels"] and not c[0]["failure"]),
               "outings": len(outings), "keptButNotExported": len(missing),
               "labelSnapshot": str(snap_file) if snap_file else None,
               "next": (f"export --sport {args.sport} --purpose {' '.join(args.purpose)} "
                        f"--sequences, then run collection again: {len(missing)} kept moments "
                        "have no exported file") if missing else None}
    if args.dry_run:
        return {**summary, "dryRun": True}
    media.mkdir(parents=True, exist_ok=True)

    def put(src: Path, info_sha: str | None, name: str) -> None:
        dest = media / name
        if not (dest.is_file() and (info_sha is None or hm.file_sha256(dest) == info_sha)):
            shutil.copyfile(src, dest)

    for clip, own, whole, seq_id in clips:
        put(Path(own["path"]), own["sha256"], f'{clip["id"]}.mp4')
        put(Path(own["path"]).parent / "poster.jpg", None, f'{clip["id"]}.jpg')
        if whole:
            put(Path(whole["path"]), whole["sha256"], f"seq-{seq_id}.mp4")
    if reel:
        put(reel_dir / "reel.mp4", rec["file"]["sha256"], "reel.mp4")
        if not (media / "reel.jpg").is_file():
            _poster_from(media / "reel.mp4", media / "reel.jpg", min(3.0, rec["durationS"] / 2))
    doc = {"version": COLLECTION_VERSION_TAG, "sport": args.sport,
           "sportName": SPORT_NAMES.get(args.sport, args.sport.title()),
           "taxonomy": tax, "labelSnapshot": snap["card"]["sha256"],
           "outings": sorted(outings.values(), key=lambda o: o["date"] or ""),
           **({"reel": reel} if reel else {}),
           "clips": [c[0] for c in clips]}
    _write(out / "collection.json", doc)
    return {**summary, "folder": str(out), "file": str(out / "collection.json")}


COLLECTION_VERSION_TAG = site.COLLECTION_VERSION


COMMANDS = {"build": cmd_build, "top": cmd_top, "page": cmd_page, "import-answers": cmd_import,
            "export": cmd_export, "showcase": cmd_showcase, "animals": cmd_animals,
            "adjust": cmd_adjust, "describe": cmd_describe, "conflicts": cmd_conflicts,
            "settle": cmd_settle, "reel": cmd_reel, "collection": cmd_collection}


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="command", required=True)
    for name in COMMANDS:
        s = sub.add_parser(name)
        s.add_argument("--reports", type=Path, required=True)
        if name == "build":
            s.add_argument("--ledgers", type=Path)
            s.add_argument("--owner-only", action="store_true",
                           help="leave out verified search proposals")
        if name == "top":
            s.add_argument("--sport")
            s.add_argument("--limit", type=int, default=20)
            s.add_argument("--ids", action="store_true", help="end each line with the moment id")
            s.add_argument("--by-animal", action="store_true",
                           help="the best of each animal you ticked (snorkeling by default)")
        if name == "page":
            s.add_argument("--tiers", nargs="+", default=["owner_best", "owner_keep", "owner_maybe"],
                           choices=lib.TIERS)
            s.add_argument("--trusted-source-root", type=Path,
                           help="footage drive; moments without a review clip are cut from it")
            s.add_argument("--top", type=int, help="only the best N moments of each sport")
            s.add_argument("--sport", help="only this sport, e.g. snorkeling")
            s.add_argument("--pad-s", type=float, default=4.0,
                           help="seconds of context each side when cutting from an original")
            s.add_argument("--more-pad-s", type=float, default=20.0,
                           help="context on a side you marked 'needs more before/after'")
        if name == "animals":
            s.add_argument("--sport", default="snorkeling")
            s.add_argument("--trusted-source-root", type=Path,
                           help="footage drive; clips without a review clip are cut from it")
            s.add_argument("--per-animal", type=int, default=6,
                           help="clips you have not judged, per animal")
            s.add_argument("--picks", type=int, default=3, help="your current best, per animal")
            s.add_argument("--pad-s", type=float, default=4.0)
            s.add_argument("--more-pad-s", type=float, default=20.0)
        if name in ("animals", "describe"):
            s.add_argument("--model", default="qwen3-vl:8b-instruct")
            s.add_argument("--ledgers", type=Path, help="for place names (roster.json)")
        if name == "describe":
            s.add_argument("--deck", help="an animals page's deck id (default: the newest)")
            s.add_argument("--max-calls", type=int, help="at most this many model calls")
            s.add_argument("--timeout", type=int, default=300)
        if name == "settle":
            s.add_argument("--moment", required=True, help="moment id (or its start), from `conflicts`")
            s.add_argument("--decision", required=True, choices=["keep", "maybe", "skip"])
            s.add_argument("--stars", type=int, choices=[1, 2, 3, 4, 5],
                           help="also rate it (default: no new rating; earlier ratings stand)")
            s.add_argument("--note")
        if name == "adjust":
            s.add_argument("--moment", help="moment id (or its start), from `top --ids`")
            s.add_argument("--file", help="or: the recording's file name ...")
            s.add_argument("--at", type=float, help="... and a second inside the moment")
            s.add_argument("--start-s", type=float, default=0.0, help="e.g. -1 starts 1 s earlier")
            s.add_argument("--end-s", type=float, default=0.0, help="e.g. 2 ends 2 s later")
        if name == "export":
            s.add_argument("--trusted-source-root", type=Path, required=True)
            s.add_argument("--sport", help="only this sport")
            s.add_argument("--tiers", nargs="+", default=["owner_best", "owner_keep"],
                           choices=lib.TIERS)
            s.add_argument("--min-stars", type=float, help="kept moments need this rating "
                           "(starred-best moments always qualify)")
            s.add_argument("--limit", type=int, help="at most this many, best first")
            s.add_argument("--include-conflicts", action="store_true")
            s.add_argument("--purpose", nargs="+", choices=["highlight", "keep", "memory", "maybe"],
                           help="only moments rated as these (default: every kept moment)")
            s.add_argument("--sequences", action="store_true",
                           help="also cut each sequence of linked moments as one file")
            s.add_argument("--more-s", type=float, default=5.0,
                           help="seconds added on each side you asked to see more of in "
                                "review, unless you trimmed the clip exactly (default 5)")
            s.add_argument("--preset", default="veryfast",
                           help="x264 preset; slower is smaller at the same quality")
            s.add_argument("--dry-run", action="store_true")
        if name == "showcase":
            s.add_argument("--ledgers", type=Path, help="for outing and trip titles (roster.json)")
            s.add_argument("--sport", help="only this sport")
            s.add_argument("--by-animal", action="store_true",
                           help="snorkeling: a section per animal with its best clips")
            s.add_argument("--per-animal", type=int, default=0,
                           help="clips per animal, best first (default 0: every kept clip)")
            s.add_argument("--limit", type=int, default=12)
            s.add_argument("--per-sport", type=int)
            s.add_argument("--min-stars", type=float)
            s.add_argument("--purpose", nargs="+", choices=["highlight", "keep", "memory"],
                           help="default: highlights only (starred best, or rated 4-5); "
                                "with --by-animal, highlights and keeps")
            s.add_argument("--sequences", action="store_true",
                           help="show an exported sequence once in place of its parts")
            s.add_argument("--base-url", help="where media/ will be served from, e.g. /highlights")
            s.add_argument("--include-notes", action="store_true",
                           help="put your private review notes in highlights.json")
            s.add_argument("--out", type=Path, help="default: <reports>/highlight-library-v1/showcase")
        if name == "reel":
            s.add_argument("--ledgers", type=Path, help="for outing and trip titles (roster.json)")
            s.add_argument("--sport", default="ski", help="default: ski")
            s.add_argument("--purpose", nargs="+", default=None,
                           choices=["highlight", "keep", "memory"],
                           help="default: highlights only (starred best, or rated 4-5); "
                                "with --falls, every kept fall whatever its rating")
            s.add_argument("--falls", action="store_true",
                           help="the private falls reel: every kept crash, into falls-reels/")
            s.add_argument("--include-friends", action="store_true",
                           help="let moments with a friend in them into the highlight reel")
            s.add_argument("--min-stars", type=float)
            s.add_argument("--order", choices=["time", "best"], default="time",
                           help="time: day by day as it happened (a chapter per outing); "
                                "best: best first")
            s.add_argument("--no-sequences", dest="sequences", action="store_false",
                           help="use each highlight's own trim, not its whole linked sequence")
            s.add_argument("--include-crashes", action="store_true",
                           help="mix falls into the highlight reel (not for the website)")
            s.add_argument("--source", choices=["web", "master"], default="web",
                           help="web: from the 1080p exports (default); master: full resolution")
            s.add_argument("--width", type=int, default=1920)
            s.add_argument("--height", type=int, default=1080)
            s.add_argument("--fps", type=int, default=60)
            s.add_argument("--fade-s", type=float, default=0.25,
                           help="fade in and out at each join (0 for hard cuts)")
            s.add_argument("--preset", default="veryfast")
            s.add_argument("--limit", type=int)
            s.add_argument("--out", type=Path, help="default: <reports>/highlight-library-v1/reels")
            s.add_argument("--dry-run", action="store_true")
        if name == "collection":
            s.add_argument("--ledgers", type=Path, help="for outing and trip titles (roster.json)")
            s.add_argument("--sport", default="ski", help="default: ski")
            s.add_argument("--purpose", nargs="+", default=["highlight", "keep"],
                           choices=["highlight", "keep", "memory"],
                           help="default: highlights and kept moments; add memory to include "
                                "moments you kept only as personal memories")
            s.add_argument("--reel", type=Path, help="a reel folder (from `reel`) to lead the page")
            s.add_argument("--include-falls", action="store_true",
                           help="put falls in the collection (default: held back)")
            s.add_argument("--include-friends", action="store_true",
                           help="put moments with a friend in them in the collection "
                                "(default: held back)")
            s.add_argument("--include-notes", action="store_true",
                           help="put your private review notes in collection.json")
            s.add_argument("--out", type=Path,
                           help="default: <reports>/highlight-library-v1/site/<sport>")
            s.add_argument("--dry-run", action="store_true")
        if name == "import-answers":
            s.add_argument("--answers", type=Path, required=True)
    return p


def main(argv=None, transport=None) -> int:
    args = parser().parse_args(argv)
    try:
        result = (cmd_describe(args, transport=transport) if args.command == "describe"
                  else COMMANDS[args.command](args))
    except (ValueError, OSError, KeyError) as error:
        print(f"[library] stopped: {error}", file=sys.stderr)
        return 3
    print(json.dumps(result, indent=2, default=str, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(run_records.main_recorded(main, "klip_highlight_library"))

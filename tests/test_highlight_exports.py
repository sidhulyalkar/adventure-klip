"""Library page cut from originals, exact exports of owner trims, and the showcase bundle.

Uses a few seconds of synthetic video made with ffmpeg; skipped where ffmpeg is missing."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from adventure_intelligence import highlight_media as hm
from adventure_intelligence import highlight_review as review

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None or shutil.which("ffprobe") is None,
                                  reason="needs ffmpeg")
A = "a" * 64
B = "b" * 64


def _cli():
    spec = importlib.util.spec_from_file_location(
        "klip_highlight_library", Path(__file__).parent.parent / "scripts" / "klip_highlight_library.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _video(path: Path, seconds: int = 30) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size=1280x720:rate=30:duration={seconds}", "-f", "lavfi", "-i",
                    f"sine=frequency=440:duration={seconds}", "-metadata", "location=+12.3+045.6/",
                    "-c:v", "libx264", "-preset", "ultrafast", "-c:a", "aac", "-shortest",
                    "-y", str(path)], check=True)
    return path


def _workspace(tmp_path: Path, original: Path, sport: str = "ski") -> Path:
    reports = tmp_path / "reports"
    disc = reports / "discovery-001"
    (disc / A).mkdir(parents=True)
    (disc / A / "source.json").write_text(json.dumps({"sizeBytes": original.stat().st_size}))
    (disc / "sources.json").write_text(json.dumps(
        [{"sourceSha256": A, "path": str(original), "sport": sport}]))
    ledgers = reports / "owner-ledgers"
    ledgers.mkdir()
    grid = {"version": "klip-owner-grid-ledger-v1", "deckSha256": "d" * 64, "index": 0,
            "clips": [{"sourceSha256": A, "startMs": 10000, "endMs": 16000}], "keep": [0], "best": 0}
    (ledgers / "owner-pairs.jsonl").write_text(json.dumps(grid) + "\n")
    (ledgers / "roster.json").write_text(json.dumps({
        "version": "klip-outing-roster-v1", "status": "owner_confirmed",
        "outings": [{"outing": "o1", "title": "First chair", "place": "Alta", "trip": "t1",
                     "sources": [{"sourceSha256": A, "activity": sport}]}],
        "trips": {"t1": {"title": "Utah week"}}}))
    return reports


def test_originals_refuse_files_outside_the_root_or_changed(tmp_path):
    reports = tmp_path / "reports"
    disc = reports / "discovery-001"
    (disc / A).mkdir(parents=True)
    src = tmp_path / "drive" / "DJI_1.MP4"
    src.parent.mkdir()
    src.write_bytes(b"x" * 100)
    (disc / A / "source.json").write_text(json.dumps({"sizeBytes": 100}))
    (disc / "sources.json").write_text(json.dumps([{"sourceSha256": A, "path": str(src), "sport": "ski"}]))
    assert hm.Originals(reports, tmp_path / "drive").path(A) == src
    with pytest.raises(ValueError, match="not under --trusted-source-root"):
        hm.Originals(reports, tmp_path / "elsewhere").path(A)
    src.write_bytes(b"x" * 101)
    with pytest.raises(ValueError, match="changed since it was hashed"):
        hm.Originals(reports, tmp_path / "drive").path(A)
    with pytest.raises(ValueError, match="neither a discovery pass"):
        hm.Originals(reports, tmp_path / "drive").path(B)


def test_page_says_why_a_clip_is_missing_and_ticks_exist_for_any_sport(tmp_path):
    item = {"role": "library", "kind": "owner_keep", "sport": "kayaking", "sourceSha256": A,
            "file": None, "day": None, "outing": None, "heldOut": False, "startMs": 0,
            "endMs": 5000}
    deck = {"deck": "x", "order": ["m"], "items": {"m": item}}
    page = review.page(deck, tmp_path, lambda i: None, {"m": "DJI_1.MP4 not found (is the drive mounted?)"})
    assert "No clip yet: DJI_1.MP4 not found" in page
    assert 'value="friend"' in page and "background:#0b0b0c" in page
    assert review.what_for("skiing") == review.WHAT["ski"]


@needs_ffmpeg
def test_page_cuts_from_original_then_trim_export_and_showcase(tmp_path, capsys):
    cli = _cli()
    original = _video(tmp_path / "drive" / "DCIM" / "DJI_20260201100000_0001_D.MP4")
    before = original.read_bytes()
    reports = _workspace(tmp_path, original)
    root = tmp_path / "drive"

    assert cli.main(["build", "--reports", str(reports)]) == 0
    capsys.readouterr()
    # Without the drive: the page says what to do instead of showing nothing.
    assert cli.main(["page", "--reports", str(reports)]) == 0
    page = json.loads(capsys.readouterr().out)
    assert page["withoutClip"] == 1 and "--trusted-source-root" in Path(page["page"]).read_text()
    # With it: a preview with 4 s of context each side is cut, and the page plays it.
    assert cli.main(["page", "--reports", str(reports), "--trusted-source-root", str(root)]) == 0
    page = json.loads(capsys.readouterr().out)
    assert page["withoutClip"] == 0 and page["clipsCutFromOriginals"] == 1
    deck = json.loads((Path(page["page"]).parent / "deck.json").read_text())
    [item_id] = deck["order"]
    assert (deck["items"][item_id]["mediaStartMs"], deck["items"][item_id]["mediaEndMs"]) == (6000, 20000)
    assert "#t=4.00,10.00" in Path(page["page"]).read_text()

    # The owner trims to 11.5-14.0 s and rates it 5; the rebuilt library takes the trim.
    answers = {"version": review.ANSWERS_VERSION, "deck": page["deck"], "answers": {
        item_id: {"decision": "keep", "stars": 5, "what": ["speed"], "note": "private",
                  "bestStartMs": 11500, "bestEndMs": 14000}}}
    f = tmp_path / "answers.json"
    f.write_text(json.dumps(answers))
    assert cli.main(["import-answers", "--reports", str(reports), "--answers", str(f)]) == 0
    assert cli.main(["build", "--reports", str(reports)]) == 0
    capsys.readouterr()

    assert cli.main(["export", "--reports", str(reports), "--trusted-source-root", str(root),
                     "--dry-run"]) == 0
    assert json.loads(capsys.readouterr().out)["wouldExport"] == 1
    assert cli.main(["export", "--reports", str(reports), "--trusted-source-root", str(root),
                     "--preset", "ultrafast"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result == {**result, "exported": 1, "failed": 0}
    [folder] = [p for p in (reports / "highlight-library-v1" / "exports").iterdir() if p.is_dir()]
    record = json.loads((folder / "export.json").read_text())
    assert (record["startMs"], record["endMs"]) == (11500, 14000)
    assert abs(record["files"]["web.mp4"]["durationS"] - 2.5) < 0.15
    assert record["files"]["master.mp4"]["width"] == 1280
    tags = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format_tags", "-of", "json",
                           str(folder / "web.mp4")], capture_output=True, text=True).stdout
    assert "location" not in tags            # no GPS in what may be published
    # A second export reuses the files.
    assert cli.main(["export", "--reports", str(reports), "--trusted-source-root", str(root),
                     "--preset", "ultrafast"]) == 0
    assert json.loads(capsys.readouterr().out)["reused"] == 1
    assert original.read_bytes() == before   # the original was only read

    out = tmp_path / "site" / "public" / "highlights"
    assert cli.main(["showcase", "--reports", str(reports), "--out", str(out),
                     "--base-url", "/highlights/media"]) == 0
    shown = json.loads(capsys.readouterr().out)
    assert shown["highlights"] == 1
    doc = json.loads((out / "highlights.json").read_text())
    [h] = doc["highlights"]
    assert h["title"] == "First chair" and h["where"] == "Alta, Utah week" and h["tags"] == ["speed"]
    assert h["video"].startswith("/highlights/media/") and "note" not in h
    assert A not in json.dumps(doc) and "DJI_" not in json.dumps(doc)
    assert (out / "media" / f'{h["id"]}.mp4').is_file() and (out / "media" / f'{h["id"]}.jpg').is_file()
    assert "<dialog" in (out / "index.html").read_text()


def test_a_single_trim_mark_keeps_its_meaning():
    # A start alone runs to the moment's end; past the moment, to the clip's end.
    assert review._trim(19048, None, 0, 40000, 10000, 30000) == ((19048, 30000), "start")
    assert review._trim(33000, None, 0, 40000, 10000, 30000) == ((33000, 40000), "start")
    assert review._trim(None, 15000, 0, 40000, 10000, 30000) == ((10000, 15000), "end")
    assert review._trim(None, 5000, 0, 40000, 10000, 30000) == ((0, 5000), "end")
    assert review._trim(9000, 8000, 0, 40000, 10000, 30000) == ((None, None), None)
    assert review._trim(50000, None, 0, 40000, 10000, 30000) == ((None, None), None)


def test_ratings_separate_highlights_from_memories_and_linked_moments_form_sequences():
    from adventure_intelligence import highlight_library as lib
    f1, f2 = "DJI_20250301100000_0001_D.MP4", "DJI_20250301100130_0002_D.MP4"   # 90 s apart

    def label(sha, s, e, stars, **kw):
        return {"item": f"{sha[:2]}{s}", "sourceSha256": sha, "startMs": s, "endMs": e,
                "decision": "keep", "stars": stars, "what": [], **kw}
    labels = [label(A, 10000, 20000, 5), label(A, 40000, 50000, 2),          # 20 s apart
              label(B, 5000, 9000, 3, moreBefore=True),                       # next file
              label(A, 70000, 75000, 1)]                                       # 20 s after
    ctx = {A: {"sport": "ski", "outing": "o1", "file": f1}, B: {"sport": "ski", "outing": "o1", "file": f2}}
    library = lib.build(lib.review_evidence(labels), ctx)
    by = {(m["sourceSha256"], m["startMs"]): m for m in library["moments"]}
    assert by[(A, 10000)]["purpose"] == "highlight" and by[(A, 40000)]["purpose"] == "memory"
    assert by[(B, 5000)]["purpose"] == "keep" and by[(B, 5000)]["wantMore"] == {"before": True, "after": False}
    # A 70-75 s ends at 10:01:15; B starts at 10:01:35 (+5 s): 20 s later, so one chain of four.
    [seq] = library["sequences"]
    assert [by[(A, 10000)]["id"], by[(A, 40000)]["id"], by[(A, 70000)]["id"], by[(B, 5000)]["id"]] == seq["members"]
    assert by[(B, 5000)]["sequence"] == {"id": seq["id"], "index": 4, "of": 4} and seq["purpose"] == "highlight"
    # Far apart: no sequence.
    apart = lib.build(lib.review_evidence([label(A, 0, 5000, 4), label(A, 200000, 205000, 4)]), ctx)
    assert apart["sequences"] == [] and all("sequence" not in m for m in apart["moments"])


def test_only_descriptions_the_owner_marked_right_reach_the_showcase(tmp_path):
    from adventure_intelligence import animal_notes as notes
    from adventure_intelligence import highlight_library as lib
    cli = _cli()

    def label(s, when, check, key):
        return {"item": f"i{s}", "sourceSha256": A, "startMs": s, "endMs": s + 5000,
                "decision": "keep", "stars": 4, "what": ["manta_ray"], "importedAt": when,
                "descriptionCheck": check, "descriptionKey": key, "descriptionModel": "qwen:8b"}
    labels = [label(0, "2026-01-02", "right", "k1"),      # the later verdict wins...
              label(0, "2026-01-01", "wrong", "k1"),
              label(60000, "2026-01-01", "partly", "k2"),
              {**label(120000, "2026-01-01", "right", "k3"), "descriptionCheck": None}]
    ctx = {A: {"sport": "snorkeling", "outing": "o1", "file": "DJI_20241225100000_0001_D.MP4"}}
    by = {m["startMs"]: m for m in lib.build(lib.review_evidence(labels), ctx)["moments"]}
    assert by[0]["descriptionCheck"] == {"check": "right", "key": "k1", "model": "qwen:8b"}
    assert by[60000]["descriptionCheck"]["check"] == "partly"
    assert by[120000]["descriptionCheck"] is None                # never checked

    reports = tmp_path / "reports"
    folder = notes.notes_folder(reports / cli.FOLDER, "qwen:8b")
    folder.mkdir(parents=True)
    answer = {"animal": "manta_ray", "count": 1, "behaviour": "at_cleaning_station",
              "behaviourNote": "Hovers over a coral head.", "lifeStage": "adult", "setting": "",
              "description": "A manta hovering over a coral head while small fish pick at it."}
    for k in ("k1", "k2"):
        (folder / f"{k}.json").write_text(json.dumps({"key": k, "answer": answer}))
    seen = cli._confirmed(by[0], reports)
    assert seen["behaviour"] == "at_cleaning_station" and seen["checkedBy"] == "owner"
    assert seen["model"] == "qwen:8b" and "setting" not in seen           # empty fields dropped
    assert cli._confirmed(by[60000], reports) is None                     # partly right stays home
    assert cli._confirmed(by[120000], reports) is None
    (folder / "k1.json").write_text(json.dumps({"key": "other", "answer": answer}))
    assert cli._confirmed(by[0], reports) is None                         # cache mismatch


@needs_ffmpeg
def test_a_sequence_exports_one_span_per_recording_joined_in_order(tmp_path):
    a = _video(tmp_path / "a.mp4", 20)
    b = _video(tmp_path / "b.mp4", 10)
    parts = [(a, {"id": "m1", "sourceSha256": A, "startMs": 2000, "endMs": 4000}),
             (a, {"id": "m2", "sourceSha256": A, "startMs": 7000, "endMs": 8000}),
             (b, {"id": "m3", "sourceSha256": B, "startMs": 1000, "endMs": 2500})]
    profile = hm.Profile(preset="ultrafast")
    record = hm.export_sequence(parts, tmp_path / "seq", "s1", profile)
    # A: 2-8 s (the gap between the two kept moments is included), then B: 1-2.5 s.
    assert [(x["startMs"], x["endMs"]) for x in record["spans"]] == [(2000, 8000), (1000, 2500)]
    assert abs(record["files"]["web.mp4"]["durationS"] - 7.5) < 0.3
    assert not (tmp_path / "seq" / "parts.partial").exists()
    assert hm.export_sequence(parts, tmp_path / "seq", "s1", profile)["reused"] is True


def test_page_shows_sequence_parts_and_import_keeps_more_context_requests(tmp_path):
    item = {"role": "library", "kind": "owner_keep", "sport": "ski", "sourceSha256": A,
            "file": None, "day": None, "outing": "o1", "heldOut": False, "startMs": 0,
            "endMs": 5000, "mediaStartMs": 0, "mediaEndMs": 9000,
            "sequence": {"id": "s", "index": 2, "of": 3}}
    deck = {"deck": "x", "order": ["m"], "items": {"m": item}}
    page = review.page(deck, tmp_path, lambda i: tmp_path / "c.mp4")
    assert "part 2 of 3 of a sequence (continues the clip above)" in page
    assert page.count('aria-pressed="false"') == 2 and page.count("<fieldset>") == 4
    answers = {"version": review.ANSWERS_VERSION, "deck": "x", "answers": {
        "m": {"decision": "keep", "moreBefore": True, "bestStartMs": 1000}}}
    out = review.import_answers(tmp_path, deck, answers, json.dumps(answers).encode())
    from adventure_intelligence import owner_labels
    [label] = owner_labels.load(tmp_path, "highlight")
    assert out["added"] == 1 and label["moreBefore"] is True and label["moreAfter"] is False
    assert (label["bestStartMs"], label["bestEndMs"], label["trimSides"]) == (1000, 5000, "start")


def test_originals_use_the_catalog_path_when_a_discovery_folder_has_no_sources_file(tmp_path):
    import sqlite3
    reports = tmp_path / "ws" / "reports"
    disc = reports / "discovery-002"
    (disc / A).mkdir(parents=True)
    (disc / "experiment.json").write_text(json.dumps({"sources": [A]}))
    (disc / A / "source.json").write_text(json.dumps({"sizeBytes": 10, "sport": "ski"}))
    src = tmp_path / "drive" / "DJI_2.MP4"
    src.parent.mkdir()
    src.write_bytes(b"x" * 10)
    db = sqlite3.connect(tmp_path / "ws" / "catalog.sqlite3")
    db.execute("CREATE TABLE assets (sha256, stored_path, size_bytes, duration)")
    db.execute("INSERT INTO assets VALUES (?,?,?,?)", (A, str(src), 10, 3.0))
    db.commit()
    db.close()
    assert hm.Originals(reports, tmp_path / "drive").path(A) == src


@needs_ffmpeg
def test_showcase_keeps_the_trimmed_highlight_and_offers_its_full_sequence(tmp_path, capsys):
    cli = _cli()
    original = _video(tmp_path / "drive" / "DCIM" / "DJI_20260201100000_0001_D.MP4")
    reports = _workspace(tmp_path, original)
    grid = {"version": "klip-owner-grid-ledger-v1", "deckSha256": "d" * 64, "index": 0,
            "clips": [{"sourceSha256": A, "startMs": 10000, "endMs": 16000},
                      {"sourceSha256": A, "startMs": 20000, "endMs": 24000}],
            "keep": [0, 1], "best": 0}
    (reports / "owner-ledgers" / "owner-pairs.jsonl").write_text(json.dumps(grid) + "\n")
    root = str(tmp_path / "drive")
    assert cli.main(["build", "--reports", str(reports)]) == 0
    assert cli.main(["export", "--reports", str(reports), "--trusted-source-root", root,
                     "--preset", "ultrafast", "--purpose", "highlight", "--sequences"]) == 0
    capsys.readouterr()
    out = tmp_path / "show"
    assert cli.main(["showcase", "--reports", str(reports), "--out", str(out), "--sequences"]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["highlights"] == 1 and result["withFullSequence"] == 1
    [h] = json.loads((out / "highlights.json").read_text())["highlights"]
    assert abs(h["durationS"] - 6.0) < 0.3                       # the highlight's own window
    assert h["sequence"]["parts"] == 2 and abs(h["sequence"]["durationS"] - 14.0) < 0.3
    assert (out / "media" / h["sequence"]["video"].rsplit("/", 1)[-1]).is_file()
    assert "Full sequence" in (out / "index.html").read_text()


def _portrait_silent(path: Path, seconds: int = 30) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    f"testsrc2=size=720x1280:rate=30:duration={seconds}",
                    "-c:v", "libx264", "-preset", "ultrafast", "-y", str(path)], check=True)
    return path


def _two_ski_days(tmp_path: Path) -> tuple[Path, str]:
    day1 = _video(tmp_path / "drive" / "DCIM" / "DJI_20260201100000_0001_D.MP4")
    day2 = _portrait_silent(tmp_path / "drive" / "DCIM" / "DJI_20260203110000_0002_D.MP4", 90)
    reports = tmp_path / "reports"
    disc = reports / "discovery-001"
    for sha, f in ((A, day1), (B, day2)):
        (disc / sha).mkdir(parents=True)
        (disc / sha / "source.json").write_text(json.dumps({"sizeBytes": f.stat().st_size}))
    (disc / "sources.json").write_text(json.dumps(
        [{"sourceSha256": A, "path": str(day1), "sport": "ski"},
         {"sourceSha256": B, "path": str(day2), "sport": "ski"}]))
    ledgers = reports / "owner-ledgers"
    ledgers.mkdir()

    def grid(i, clips, keep, best):
        return json.dumps({"version": "klip-owner-grid-ledger-v1", "deckSha256": "d" * 64,
                           "index": i, "clips": clips, "keep": keep, "best": best})
    # Day 2 is listed first: the reel must still play day 1 first.
    (ledgers / "owner-pairs.jsonl").write_text("\n".join([
        grid(0, [{"sourceSha256": B, "startMs": 5000, "endMs": 9000},
                 {"sourceSha256": B, "startMs": 80000, "endMs": 83000}], [0, 1], 0),
        # Day 1: a best and the moment right after it, linked as one sequence.
        grid(1, [{"sourceSha256": A, "startMs": 10000, "endMs": 16000},
                 {"sourceSha256": A, "startMs": 20000, "endMs": 24000}], [0, 1], 0)]) + "\n")
    (ledgers / "roster.json").write_text(json.dumps({
        "version": "klip-outing-roster-v1", "status": "owner_confirmed",
        "outings": [{"outing": "o1", "title": "First chair", "place": "Alta", "trip": "t1",
                     "sources": [{"sourceSha256": A, "activity": "ski"}]},
                    {"outing": "o2", "title": "Powder day", "place": "Alta", "trip": "t1",
                     "sources": [{"sourceSha256": B, "activity": "ski"}]}],
        "trips": {"t1": {"title": "Utah week"}}}))
    return reports, str(tmp_path / "drive")


@needs_ffmpeg
def test_reel_joins_every_ski_highlight_day_by_day_with_a_chapter_per_day(tmp_path, capsys):
    cli = _cli()
    reports, root = _two_ski_days(tmp_path)
    R = ["--reports", str(reports)]
    assert cli.main(["build", *R]) == 0
    capsys.readouterr()

    # Nothing exported yet: the reel says what to run instead of making an empty video.
    assert cli.main(["reel", *R, "--dry-run"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["clips"] == 0 and plan["keptButNotExported"] == 2 and "export" in plan["next"]

    assert cli.main(["export", *R, "--trusted-source-root", root, "--preset", "ultrafast",
                     "--purpose", "highlight", "--sequences"]) == 0
    capsys.readouterr()
    before = {p: p.read_bytes() for p in (reports / "highlight-library-v1" / "exports").rglob("*.mp4")}

    out = tmp_path / "reels"
    assert cli.main(["reel", *R, "--out", str(out), "--preset", "ultrafast", "--fps", "30"]) == 0
    result = json.loads(capsys.readouterr().out)
    # Day 1's park line plays whole (10-24 s), then day 2's best (4 s); the plain keep on
    # day 2 is not a highlight and stays out.
    assert result["clips"] == 2 and result["keptButNotExported"] == 0
    assert abs(result["seconds"] - 18.0) < 0.5
    assert [c.split(" ", 1)[1] for c in result["chapters"]] == [
        "First chair (Alta, Utah week)", "Powder day (Alta, Utah week)"]
    reel = Path(result["reel"])
    info = json.loads(subprocess.run(
        ["ffprobe", "-v", "error", "-show_streams", "-show_chapters", "-show_format", "-of", "json",
         str(reel)], capture_output=True, text=True).stdout)
    video = next(s for s in info["streams"] if s["codec_type"] == "video")
    assert (video["width"], video["height"]) == (1920, 1080)   # portrait day pillarboxed
    assert any(s["codec_type"] == "audio" for s in info["streams"])  # silence where none
    assert len(info["chapters"]) == 2 and abs(float(info["chapters"][1]["start_time"]) - 14) < 0.5
    assert "location" not in json.dumps(info["format"].get("tags", {}))
    record = json.loads(Path(result["record"]).read_text())
    assert record["clips"][0]["sequence"] and record["clips"][1]["day"] == "2026-02-03"

    # Same inputs: the reel is reused. Own trims only: a different reel, the old one kept.
    assert cli.main(["reel", *R, "--out", str(out), "--preset", "ultrafast", "--fps", "30"]) == 0
    assert json.loads(capsys.readouterr().out)["reused"] is True
    assert cli.main(["reel", *R, "--out", str(out), "--preset", "ultrafast", "--fps", "30",
                     "--no-sequences"]) == 0
    trims = json.loads(capsys.readouterr().out)
    assert abs(trims["seconds"] - 10.0) < 0.5 and trims["reel"] != result["reel"]
    assert reel.is_file()
    assert all(p.read_bytes() == b for p, b in before.items())   # exports only read


def _label(reports: Path, sha: str, start: int, end: int, decision: str, stars, what: list[str]):
    from adventure_intelligence import owner_labels
    item = {"item": f"t:{sha[:4]}:{start}", "sourceSha256": sha, "startMs": start, "endMs": end,
            "sport": "ski", "decision": decision, "what": what, "stars": stars,
            "bestStartMs": None, "bestEndMs": None, "moreBefore": False, "moreAfter": False,
            "note": "private note"}
    owner_labels.append(reports, "highlight", deck="test", answers_sha256="e" * 64, items=[item])


@needs_ffmpeg
def test_collection_sorts_kept_ski_moments_into_ticked_categories_and_holds_falls_back(
        tmp_path, capsys):
    cli = _cli()
    reports, root = _two_ski_days(tmp_path)
    (reports / "owner-ledgers" / "owner-pairs.jsonl").unlink()     # only the review ticks below
    _label(reports, A, 2000, 6000, "keep", 5, ["speed", "jump"])  # best: a line ...
    _label(reports, A, 8000, 12000, "keep", 3, ["jump", "crash"])  # ... and the crash after it
    _label(reports, B, 5000, 9000, "keep", 4, ["powder", "trees", "nothing_special"])
    _label(reports, B, 80000, 84000, "keep", 2, ["scenery"])       # a personal memory
    _label(reports, B, 50000, 53000, "skip", None, ["lift_or_line"])
    R = ["--reports", str(reports)]
    assert cli.main(["build", *R]) == 0
    capsys.readouterr()

    # Labels are snapshotted even before anything is exported; the site part says what to run.
    assert cli.main(["collection", *R, "--dry-run"]) == 0
    dry = json.loads(capsys.readouterr().out)
    assert dry["clips"] == 0 and dry["keptButNotExported"] == 2 and "export" in dry["next"]
    assert dry["heldBack"] == {"falls": 1, "friends": 0}

    assert cli.main(["export", *R, "--trusted-source-root", root, "--preset", "ultrafast",
                     "--sequences"]) == 0
    capsys.readouterr()
    out = tmp_path / "site"
    assert cli.main(["collection", *R, "--out", str(out)]) == 0
    result = json.loads(capsys.readouterr().out)
    # The fall is held back from the website; it lives in the private falls reel instead.
    assert result == {**result, "clips": 2, "failures": 0, "keptButNotExported": 0,
                      "heldBack": {"falls": 1, "friends": 0},
                      "byCategory": {"speed": 1, "jump": 1, "powder": 1, "trees": 1}}
    doc = json.loads((out / "collection.json").read_text())
    assert doc["version"] == "klip-site-collection-v1"
    assert doc["taxonomy"]["categories"][:4] == ["speed", "jump", "park", "halfpipe"]
    assert "crash" not in doc["taxonomy"]["categories"] and doc["taxonomy"]["failure"] == ["crash"]
    assert "friend" not in doc["taxonomy"]["categories"] and doc["taxonomy"]["private"] == ["friend"]
    best, powder = doc["clips"]                                  # best first, then by rating
    assert best["best"] and best["labels"] == ["speed", "jump"] and not best["failure"]
    assert powder["labels"] == ["powder", "trees"] and powder["stars"] == 4
    assert not any(c["failure"] for c in doc["clips"])
    # The line and the fall are one linked sequence, so the line plays on its own trim: the
    # whole sequence would carry the fall onto the page.
    assert "sequence" not in best
    assert (best["title"], best["place"], best["trip"]) == ("First chair", "Alta", "Utah week")
    assert [o["title"] for o in doc["outings"]] == ["First chair", "Powder day"]
    for c in doc["clips"]:
        assert (out / c["video"]).is_file() and (out / c["poster"]).is_file()
    assert not list((out / "media").glob("seq-*.mp4"))
    text = json.dumps(doc)
    assert A not in text and B not in text and "DJI_" not in text and "private note" not in text

    # The private label snapshot: same labels, same file; it carries what the site leaves out.
    snaps = sorted((reports / "highlight-library-v1" / "label-snapshots").glob("*.jsonl"))
    assert len(snaps) == 1 and snaps[0].name.startswith("ski-")
    lines = [json.loads(x) for x in snaps[0].read_text().splitlines()]
    assert {x["sourceSha256"] for x in lines} == {A, B} and all(x["evidence"] for x in lines)
    card = json.loads(snaps[0].with_suffix("").with_suffix(".card.json").read_text())
    assert card["moments"] == 3 and card["failures"] == 1 and card["outings"] == 2
    assert card["version"] == "klip-owner-label-snapshot-v2"
    assert doc["labelSnapshot"] == card["sha256"]

    # Memories only on request; a reel can lead the page.
    assert cli.main(["reel", *R, "--out", str(tmp_path / "reels"), "--preset", "ultrafast",
                     "--fps", "30"]) == 0
    reel_dir = Path(json.loads(capsys.readouterr().out)["reel"]).parent
    assert cli.main(["collection", *R, "--out", str(out), "--purpose", "highlight", "keep",
                     "memory", "--reel", str(reel_dir)]) == 0
    again = json.loads(capsys.readouterr().out)
    assert again["clips"] == 3 and again["heldBack"]["falls"] == 1
    doc = json.loads((out / "collection.json").read_text())
    assert doc["reel"]["chapters"][0]["title"].startswith("First chair")
    assert (out / "media" / "reel.mp4").is_file() and (out / "media" / "reel.jpg").is_file()
    assert len(list((reports / "highlight-library-v1" / "label-snapshots").glob("*.jsonl"))) == 2


@needs_ffmpeg
def test_falls_get_their_own_private_reel_and_never_reach_the_highlights_or_the_site(
        tmp_path, capsys):
    cli = _cli()
    reports, root = _two_ski_days(tmp_path)
    (reports / "owner-ledgers" / "owner-pairs.jsonl").unlink()
    _label(reports, A, 2000, 6000, "keep", 5, ["speed"])          # a line ...
    _label(reports, A, 8000, 12000, "keep", 4, ["crash"])         # ... and its fall: linked
    _label(reports, B, 5000, 9000, "keep", 2, ["crash"])          # a fall on its own, rated low
    _label(reports, B, 30000, 34000, "keep", 5, ["powder", "friend"])  # a friend in it
    R = ["--reports", str(reports)]
    assert cli.main(["build", *R]) == 0
    assert cli.main(["export", *R, "--trusted-source-root", root, "--preset", "ultrafast",
                     "--sequences", "--purpose", "highlight", "keep", "memory"]) == 0
    capsys.readouterr()

    # Highlight reel: no falls, no friend moments; the line plays on its own trim.
    assert cli.main(["reel", *R, "--dry-run"]) == 0
    plan = json.loads(capsys.readouterr().out)
    assert plan["kind"] == "highlights" and plan["clips"] == 1

    # Falls reel: both falls whatever their rating, the linked one with its line, into its
    # own folder.
    assert cli.main(["reel", *R, "--dry-run", "--falls"]) == 0
    falls = json.loads(capsys.readouterr().out)
    assert falls["kind"] == "falls" and falls["clips"] == 2
    assert any("[part" in line for line in falls["order"])
    assert cli.main(["reel", *R, "--falls", "--preset", "ultrafast", "--fps", "30"]) == 0
    made = json.loads(capsys.readouterr().out)
    falls_dir = Path(made["reel"]).parent
    assert falls_dir.parent.name == "falls-reels"

    # The website refuses the falls reel, and holds the falls and the friend moment back.
    out = tmp_path / "site"
    assert cli.main(["collection", *R, "--out", str(out), "--reel", str(falls_dir)]) == 3
    capsys.readouterr()
    assert cli.main(["collection", *R, "--out", str(out)]) == 0
    site = json.loads(capsys.readouterr().out)
    assert site["clips"] == 1 and site["heldBack"] == {"falls": 1, "friends": 1}
    doc = json.loads((out / "collection.json").read_text())
    assert [c["labels"] for c in doc["clips"]] == [["speed"]]

    # Opt-ins exist for a private version, never the default.
    assert cli.main(["reel", *R, "--dry-run", "--include-crashes", "--include-friends"]) == 0
    assert json.loads(capsys.readouterr().out)["clips"] == 2


def test_export_widens_a_cut_where_the_owner_asked_to_see_more_but_never_past_a_trim():
    cli = _cli()
    m = {"id": "x", "startMs": 10_000, "endMs": 16_000, "windowBasis": "owner_judged",
         "wantMore": {"before": False, "after": True}}
    cut = cli.with_more(m, 5000)
    assert (cut["startMs"], cut["endMs"]) == (10_000, 21_000)
    assert cut["libraryWindow"] == [10_000, 16_000] and cut["id"] == "x"
    assert m["endMs"] == 16_000                                   # the library is untouched
    both = cli.with_more({**m, "startMs": 2000, "wantMore": {"before": True, "after": True}}, 5000)
    assert (both["startMs"], both["endMs"]) == (0, 21_000)        # never before the file starts
    assert cli.with_more({**m, "windowBasis": "owner_trim"}, 5000)["endMs"] == 16_000
    assert cli.with_more({**m, "wantMore": {}}, 5000)["endMs"] == 16_000
    assert cli.with_more(m, 0)["endMs"] == 16_000

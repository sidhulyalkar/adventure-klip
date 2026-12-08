"""Snorkeling animal by animal: owner ticks decide, guesses only sort the hunt page; adjust."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil

import pytest

from adventure_intelligence import highlight_library as lib
from adventure_intelligence import highlight_review as review
from adventure_intelligence import snorkel_animals as animals

A, B, C = "a" * 64, "b" * 64, "c" * 64
needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")


def _cli():
    spec = importlib.util.spec_from_file_location(
        "klip_highlight_library", Path(__file__).parent.parent / "scripts" / "klip_highlight_library.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _label(sha, s, e, decision="keep", stars=None, what=(), item=None, **kw):
    return {"item": item or f"{sha[:2]}{s}", "sourceSha256": sha, "startMs": s, "endMs": e,
            "decision": decision, "stars": stars, "what": list(what), **kw}


CTX = {A: {"sport": "snorkeling", "outing": "o1", "file": "DJI_20241227104236_0077_D.MP4"},
       B: {"sport": "snorkeling", "outing": "o1", "file": "DJI_20241227110000_0080_D.MP4"},
       C: {"sport": "ski", "outing": "o2", "file": "DJI_20260228143056_0186_D.MP4"}}


def _cand(cid, sha, s, e, top, score):
    return {"id": cid, "kind": "animal", "sport": "snorkeling", "sourceSha256": sha,
            "startMs": s, "endMs": e, "top": top, "score": score, "file": CTX[sha]["file"]}


def test_owner_ticks_pick_the_best_of_each_animal_and_verifier_guesses_stay_apart():
    labels = [_label(A, 0, 26000, stars=5, what=["manta_ray"]),
              _label(A, 31000, 56000, stars=4, what=["manta_ray"]),
              _label(A, 100000, 110000, stars=3, what=["shark", "stingray"]),
              _label(A, 200000, 210000, stars=1, what=["other_animal"]),
              _label(C, 0, 60000, stars=5, what=["jump"])]
    proposal = lib.proposal_evidence([_cand("p1", A, 0, 20000, "manta_ray", 5.0)],
                                     {"p1": {"verdict": "verified", "animal": "eagle_ray"}})
    library = lib.build(lib.review_evidence(labels) + proposal, CTX)
    best = animals.best_by_animal(library, per_animal=3)
    assert list(best) == ["manta_ray", "stingray", "shark"]          # memories (1 star) left out
    assert [m["stars"] for m in best["manta_ray"]] == [5, 4]
    assert best["shark"] == best["stingray"]                          # one clip, both animals
    manta = best["manta_ray"][0]
    assert manta["what"] == ["manta_ray"] and manta["modelWhat"] == ["eagle_ray"]
    every = animals.best_by_animal(library, purposes=("highlight", "keep", "memory"))
    assert "fish" in every


def test_hunt_shows_unjudged_clips_by_best_guess_and_never_reshows_judged_ones():
    labels = [_label(A, 0, 26000, stars=5, what=["manta_ray"]),
              _label(B, 50000, 60000, decision="skip")]
    library = lib.build(lib.review_evidence(labels), CTX)
    candidates = [
        _cand("seen", A, 2000, 20000, "manta_ray", 9.0),          # same moment as the pick
        _cand("skipped", B, 50000, 58000, "shark", 8.0),          # same moment as a skip
        _cand("ray-a", B, 0, 10000, "manta_ray", 4.0),            # verifier: stingray
        _cand("ray-b", B, 20000, 30000, "manta_ray", 6.0),        # unverified
        _cand("ray-c", B, 21000, 29000, "eagle_ray", 5.5),        # same moment as ray-b
        _cand("empty", B, 70000, 80000, "shark", 7.0),            # verifier: no animal
        _cand("turtle", B, 90000, 100000, "sea_turtle", 4.5)]
    results = {"ray-a": {"status": "accepted", "verdict": "verified", "animal": "stingray"},
               "empty": {"status": "accepted", "verdict": "rejected", "animal": "no_animal"}}
    hunt = animals.hunt(library, candidates, results, fresh_per_animal=5)
    by = {s["animal"]: s for s in hunt["sections"]}
    assert list(by) == ["manta_ray", "ray", "sea_turtle"]
    assert [m["stars"] for m in by["manta_ray"]["picks"]] == [5]
    assert [c["id"] for c in by["manta_ray"]["fresh"]] == ["ray-b"]
    # search: manta, verifier: stingray -> only "a ray"
    assert [(c["id"], c["guessFrom"]) for c in by["ray"]["fresh"]] == [
        ("ray-a", "search and verifier disagree")]
    agree = {"ray-a": {"status": "accepted", "verdict": "verified", "animal": "manta_ray"}}
    assert animals.guess(candidates[2], agree["ray-a"]) == ("manta_ray", "verifier")
    shark = {"status": "accepted", "verdict": "verified", "animal": "stingray"}
    assert animals.guess(candidates[1], shark) == ("stingray", "verifier")
    assert [c["id"] for c in by["sea_turtle"]["fresh"]] == ["turtle"]


def test_a_later_trim_replaces_an_earlier_one_even_if_longer():
    labels = [_label(A, 0, 30000, stars=5, what=["manta_ray"], bestStartMs=0, bestEndMs=26000,
                     importedAt="2026-11-27T10:00:00+00:00"),
              _label(A, 0, 26000, stars=5, what=["manta_ray"], bestStartMs=0, bestEndMs=28000,
                     item="adjust:x", importedAt="2026-11-28T10:00:00+00:00")]
    [m] = lib.build(lib.review_evidence(labels), CTX)["moments"]
    assert (m["startMs"], m["endMs"], m["windowBasis"]) == (0, 28000, "owner_trim")


def _workspace(tmp_path: Path) -> Path:
    reports = tmp_path / "reports"
    disc = reports / "discovery-001"
    (disc / A).mkdir(parents=True)
    (disc / A / "source.json").write_text(json.dumps({"sizeBytes": 1}))
    (disc / "sources.json").write_text(json.dumps(
        [{"sourceSha256": A, "path": str(tmp_path / CTX[A]["file"]), "sport": "snorkeling"}]))
    ledgers = reports / "owner-ledgers"
    ledgers.mkdir()
    grid = {"version": "klip-owner-grid-ledger-v1", "deckSha256": "d" * 64, "index": 0,
            "clips": [{"sourceSha256": A, "startMs": 0, "endMs": 26000}], "keep": [0], "best": 0}
    (ledgers / "owner-pairs.jsonl").write_text(json.dumps(grid) + "\n")
    review.owner_labels.append(reports, "highlight", deck="d0", answers_sha256="0" * 64, items=[
        {"item": "m1", "sourceSha256": A, "startMs": 0, "endMs": 26000, "sport": "snorkeling",
         "decision": "keep", "stars": 5, "what": ["manta_ray"], "bestStartMs": None,
         "bestEndMs": None}])
    run = reports / "highlight-search-v1" / "runs" / "r1"
    run.mkdir(parents=True)
    (run.parent.parent / "latest.json").write_text(json.dumps({"run": "r1"}))
    cand = {**_cand("t1", A, 300000, 310000, "sea_turtle", 6.0), "file": None}
    (run / "candidates.json").write_text(json.dumps({"candidates": [cand], "audit": []}))
    return reports


def test_adjust_extends_a_kept_moment_as_a_new_owner_trim(tmp_path, capsys):
    cli = _cli()
    reports = _workspace(tmp_path)
    assert cli.main(["build", "--reports", str(reports)]) == 0
    capsys.readouterr()
    assert cli.main(["adjust", "--reports", str(reports), "--file", CTX[A]["file"], "--at", "3",
                     "--end-s", "2"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["added"] == 1 and out["to"] == [0, 28000]
    assert cli.main(["build", "--reports", str(reports)]) == 0
    capsys.readouterr()
    library = json.loads((reports / "highlight-library-v1" / "library.json").read_text())
    [m] = [m for m in library["moments"] if m["tier"] == "owner_best"]
    assert (m["startMs"], m["endMs"], m["stars"]) == (0, 28000, 5.0)
    assert cli.main(["adjust", "--reports", str(reports), "--file", "nope.MP4", "--at", "1"]) != 0
    assert "0 kept moments match" in capsys.readouterr().err


def test_animals_page_has_a_section_per_animal_and_its_answers_import(tmp_path, capsys):
    cli = _cli()
    reports = _workspace(tmp_path)
    assert cli.main(["build", "--reports", str(reports)]) == 0
    capsys.readouterr()
    assert cli.main(["animals", "--reports", str(reports)]) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["sections"] == {"manta_ray": {"picks": 1, "fresh": 0},
                               "sea_turtle": {"picks": 0, "fresh": 1}}
    page = Path(out["page"]).read_text()
    assert '<h2 class="section" id="s-manta_ray">Manta ray</h2>' in page
    assert "data-optional=1" in page and "search guess: sea turtle" in page
    assert "pass --trusted-source-root to cut one" in page
    deck = json.loads((Path(out["page"]).parent / "deck.json").read_text())
    turtle = next(k for k in deck["order"] if k.startswith("sea_turtle:"))
    answers = {"version": review.ANSWERS_VERSION, "deck": deck["deck"], "answers": {
        turtle: {"decision": "keep", "stars": 5, "what": ["sea_turtle"]}}}
    f = tmp_path / "a.json"
    f.write_text(json.dumps(answers))
    assert cli.main(["import-answers", "--reports", str(reports), "--answers", str(f)]) == 0
    assert json.loads(capsys.readouterr().out)["added"] == 1
    assert cli.main(["build", "--reports", str(reports)]) == 0
    capsys.readouterr()
    assert cli.main(["top", "--reports", str(reports), "--by-animal"]) == 0
    top = json.loads(capsys.readouterr().out)
    assert list(top) == ["Manta ray", "Sea turtle"]


@needs_ffmpeg
def test_showcase_by_animal_has_a_section_per_animal(tmp_path, capsys):
    import subprocess
    cli = _cli()
    reports = _workspace(tmp_path)
    original = tmp_path / CTX[A]["file"]
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=40", "-c:v", "libx264", "-preset",
                    "ultrafast", "-y", str(original)], check=True)
    (reports / "discovery-001" / A / "source.json").write_text(
        json.dumps({"sizeBytes": original.stat().st_size}))
    review.owner_labels.append(reports, "highlight", deck="d1", answers_sha256="1" * 64, items=[
        {"item": "m2", "sourceSha256": A, "startMs": 30000, "endMs": 36000, "sport": "snorkeling",
         "decision": "keep", "stars": 3, "what": ["shark", "fish_school"],
         "bestStartMs": None, "bestEndMs": None}])
    assert cli.main(["build", "--reports", str(reports)]) == 0
    assert cli.main(["export", "--reports", str(reports), "--trusted-source-root", str(tmp_path),
                     "--sport", "snorkeling", "--preset", "ultrafast"]) == 0
    capsys.readouterr()
    out = tmp_path / "show"
    assert cli.main(["showcase", "--reports", str(reports), "--sport", "snorkeling",
                     "--by-animal", "--out", str(out)]) == 0
    result = json.loads(capsys.readouterr().out)
    assert result["byAnimal"] == {"manta_ray": 1, "shark": 1, "fish": 1}
    doc = json.loads((out / "highlights.json").read_text())
    assert [h["animalName"] for h in doc["highlights"]] == ["Manta ray", "Shark", "Fish and reef life"]
    page = (out / "index.html").read_text()
    assert page.count('<h2 class="animal">') == 3 and page.count('<main class="grid">') == 3


TURTLE = {"animal": "sea_turtle", "otherAnimal": "", "count": 1, "behaviour": "resting_on_bottom",
          "behaviourNote": "It lies still beside a coral head, then lifts off.",
          "size": "unclear", "sizeBasis": "no_size_reference", "lifeStage": "unclear",
          "lifeStageReason": "", "setting": "coral_reef",
          "visibleFeatures": "rounded beak, smooth shell",
          "description": "A green-looking turtle rests by a coral head and then swims off."}


def test_description_answers_are_checked_for_unsupported_claims():
    from adventure_intelligence import animal_notes as notes
    assert notes.check(TURTLE, 8) == []
    bad = {**TURTLE, "size": "about_a_person", "lifeStage": "adult",
           "description": "In the morning the snorkeler pets the turtle."}
    problems = notes.check(bad, 8)
    assert "without a size reference, size must be unclear" in problems
    assert "without a size reference, lifeStage must be unclear" in problems
    assert any("morning" in p for p in problems) and any("pet" in p for p in problems)
    assert "says it shows: sea_turtle" in notes.prompt([0, 1000], 2000, ["sea_turtle"])
    assert notes.regional("shark", "Mo'orea lagoon, French Polynesia trip")
    assert notes.regional("shark", "Lake Tahoe") == []


@needs_ffmpeg
def test_describe_adds_model_notes_and_species_facts_to_the_same_page(tmp_path, capsys):
    import subprocess
    cli = _cli()
    reports = _workspace(tmp_path)
    original = tmp_path / CTX[A]["file"]
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc2=size=640x360:rate=30:duration=320", "-c:v", "libx264", "-preset",
                    "ultrafast", "-y", str(original)], check=True)
    (reports / "discovery-001" / A / "source.json").write_text(
        json.dumps({"sizeBytes": original.stat().st_size}))
    assert cli.main(["build", "--reports", str(reports)]) == 0
    assert cli.main(["animals", "--reports", str(reports), "--trusted-source-root", str(tmp_path)]) == 0
    calls = []

    def transport(body):
        calls.append(body)
        return {"message": {"content": json.dumps(TURTLE)}, "done_reason": "stop",
                "prompt_eval_count": 10, "eval_count": 5}
    capsys.readouterr()
    assert cli.main(["describe", "--reports", str(reports), "--max-calls", "1"], transport=transport) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["asked"] == 1 and out["described"] == 1 and out["stillWithout"] == 1
    assert cli.main(["describe", "--reports", str(reports)], transport=transport) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["asked"] == 1 and out["stillWithout"] == 0 and len(calls) == 2
    # The owner's tick is passed on for his own pick; nothing is passed for unjudged clips.
    prompts = [c["messages"][0]["content"] for c in calls]
    assert sum("says it shows: manta_ray" in p for p in prompts) == 1
    page = Path(out["page"]).read_text()
    assert "What the model sees" in page and "check it" in page and "resting on the bottom" in page
    assert "size unclear (nothing in frame to compare with)" in page
    assert "About the manta ray" in page and "About the sea turtle" in page
    assert page.count('class="dc"') == 2 * 3
    # Same deck, so answers already given on the page stay; a third run asks nothing.
    assert cli.main(["describe", "--reports", str(reports)], transport=transport) == 0
    assert json.loads(capsys.readouterr().out)["asked"] == 0 and len(calls) == 2
    deck = json.loads((Path(out["page"]).parent / "deck.json").read_text())
    pick = next(k for k in deck["order"] if k.startswith("manta_ray:"))
    answers = {"version": review.ANSWERS_VERSION, "deck": deck["deck"], "answers": {
        pick: {"decision": "keep", "stars": 5, "what": ["manta_ray"], "descriptionCheck": "partly"}}}
    f = tmp_path / "a.json"
    f.write_text(json.dumps(answers))
    assert cli.main(["import-answers", "--reports", str(reports), "--answers", str(f)]) == 0
    labels = review.owner_labels.load(reports, "highlight")
    assert labels[-1]["descriptionCheck"] == "partly" and labels[-1]["descriptionModel"]


def test_every_kept_clip_of_an_animal_when_uncapped_and_a_star_floor():
    labels = [_label(A, i * 20000, i * 20000 + 10000, stars=s, what=["shark"])
              for i, s in enumerate([3, 5, 4, None, 4, 2])]
    library = lib.build(lib.review_evidence(labels), CTX)
    assert len(animals.best_by_animal(library, per_animal=2)["shark"]) == 2
    every = animals.best_by_animal(library, per_animal=0)["shark"]
    assert [m.get("stars") for m in every] == [5, 4, 4, 3, None]      # best first; 2 is a memory
    assert every[0]["tier"] == "owner_best"
    floor = animals.best_by_animal(library, per_animal=0, min_stars=4)["shark"]
    assert [m.get("stars") for m in floor] == [5, 4, 4]


def test_another_animal_beside_a_named_one_is_not_reef_fish():
    assert animals.animals_of(["shark", "other_animal", "companion"]) == ["shark"]
    assert animals.animals_of(["manta_ray", "other_animal"]) == ["manta_ray"]
    assert animals.animals_of(["other_animal", "reef_or_scenery"]) == ["fish"]
    assert animals.animals_of(["fish_school", "other_animal", "shark"]) == ["fish", "shark"]

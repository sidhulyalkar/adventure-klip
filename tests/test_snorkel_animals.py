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

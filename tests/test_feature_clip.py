"""klip_feature_clip: recipe checks, the filter graph, and a real cut of synthetic video."""
from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import shutil
import subprocess

import pytest

ROOT = Path(__file__).parent.parent


def _cli():
    spec = importlib.util.spec_from_file_location("klip_feature_clip", ROOT / "scripts" / "klip_feature_clip.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _recipe(**kw):
    return {"version": "klip-feature-recipe-v1", "name": "t", "source": {"sha256": "x"},
            "segments": [{"startS": 1.0, "endS": 4.0, "crop": [0.1, 0.1, 0.8, 0.5]},
                         {"startS": 6.0, "endS": 7.0, "crop": [0, 0.3, 0.8, 0.5]}],
            "crossfadeS": 0.3, **kw}


def test_recipes_are_checked():
    cli = _cli()
    assert cli.check(_recipe()) == []
    bad = _recipe(segments=[{"startS": 2, "endS": 1, "crop": [0.5, 0, 0.6, 1]}])
    problems = cli.check(bad)
    assert any("start must be before end" in p for p in problems)
    assert any("inside the frame" in p for p in problems)
    for name in ("blue-whale-los-cabos.json", "blue-whale-los-cabos-close.json"):
        assert cli.check(json.loads((ROOT / "docs" / "feature-recipes" / name).read_text())) == []


def test_filter_graph_durations_account_for_speed_and_crossfade():
    cli = _cli()
    graph, seconds = cli.filtergraph(_recipe(speed=0.5), hdr=True)
    assert seconds == pytest.approx(3 / 0.5 + 1 / 0.5 - 0.3 / 0.5)
    assert "tonemap" in graph and "xfade" in graph and "crop=iw*0.8:ih*0.5:iw*0.1:ih*0.1" in graph
    graph, seconds = cli.filtergraph(_recipe(segments=[{"startS": 0, "endS": 2}]), hdr=False)
    assert seconds == 2 and "tonemap" not in graph and "xfade" not in graph


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_a_recipe_cuts_a_clean_clip_without_metadata(tmp_path):
    cli = _cli()
    src = tmp_path / "IMG_1.MOV"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=60:duration=8",
                    "-f", "lavfi", "-i", "sine=duration=8", "-metadata", "location=+22.8-109.9/",
                    "-c:v", "libx264", "-preset", "ultrafast", "-shortest", "-y", str(src)], check=True)
    recipe = _recipe(speed=0.5, width=640, source={"sha256": cli.file_sha256(src)})
    f = tmp_path / "r.json"
    f.write_text(json.dumps(recipe))
    assert cli.main(["--recipe", str(f), "--source", str(src), "--out", str(tmp_path / "o"),
                     "--preset", "ultrafast"]) == 0
    out = tmp_path / "o" / "t.mp4"
    probe = json.loads(subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                                       "format=duration:format_tags:stream=codec_type",
                                       "-of", "json", str(out)], capture_output=True, text=True).stdout)
    assert abs(float(probe["format"]["duration"]) - 7.4) < 0.15
    assert [s["codec_type"] for s in probe["streams"]] == ["video"]        # no audio
    assert "location" not in json.dumps(probe["format"].get("tags", {}))
    assert (tmp_path / "o" / "t.jpg").is_file() and json.loads((tmp_path / "o" / "t.json").read_text())["files"]
    f.write_text(json.dumps({**recipe, "source": {"sha256": "0" * 64}}))
    assert cli.main(["--recipe", str(f), "--source", str(src), "--out", str(tmp_path / "o")]) == 2

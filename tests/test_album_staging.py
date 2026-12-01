import importlib.util
import json
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location(
    "stage", Path(__file__).parent.parent / "scripts" / "klip_stage_albums.py")
stage = importlib.util.module_from_spec(spec)
spec.loader.exec_module(stage)


def fixture(tmp_path):
    folder = tmp_path / "collection"
    media = folder / "media"
    media.mkdir(parents=True)
    (media / "one.mp4").write_bytes(b"same")
    (media / "two.mp4").write_bytes(b"same")
    (media / "crash.mp4").write_bytes(b"crash")
    (media / "reel.mp4").write_bytes(b"compilation")
    def clip(name, labels, **kw):
        return {"sport": "ski", "labelSource": "owner", "purpose": "keep",
                "video": f"media/{name}.mp4", "labels": labels, **kw}
    doc = {"version": "klip-site-collection-v1", "sport": "ski",
           "taxonomy": {"categories": ["speed", "jump"]},
           "clips": [clip("one", ["speed"], stars=5), clip("two", ["jump"]),
                     clip("crash", [], failure=True)],
           "reel": {"video": "media/reel.mp4"}}
    (folder / "collection.json").write_text(json.dumps(doc))
    return folder


def test_dedup_membership_and_reel_approval(tmp_path, monkeypatch):
    folder = fixture(tmp_path)
    monkeypatch.setattr(stage, "verify", lambda p: None)
    assets = stage.plan([folder])
    assert len(assets) == 1
    row = next(iter(assets.values()))
    assert {"Klip | Skiing | Speed", "Klip | Skiing | Jump",
            "Klip | Skiing | Best moments"} <= row["albums"]
    out = tmp_path / "out"
    assert stage.write(assets, out) == stage.write(assets, out)
    assert len(list((out / "videos").glob("*.mp4"))) == 1
    reel = stage.digest(folder / "media" / "reel.mp4")
    assert len(stage.plan([folder], [reel])) == 2
    with pytest.raises(ValueError):
        stage.plan([folder], ["wrong"])


def test_refuses_path_traversal(tmp_path):
    folder = fixture(tmp_path)
    with pytest.raises(ValueError):
        stage.source(folder, "media/../collection.json")

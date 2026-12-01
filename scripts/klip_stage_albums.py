#!/usr/bin/env python3
"""Prepare a local upload plan from Klip site collections; never uploads or shares.

One content-addressed copy per distinct video; album membership is many-to-many.
Use the CSV for manual upload to Google Photos. Keep this folder private until reviewed.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess

SPORTS = {"snorkeling": "Snorkeling", "ski": "Skiing", "bike": "Mountain biking"}
SAFE = re.compile(r"^media/[A-Za-z0-9_-]+\.mp4$")


def digest(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
        return h.hexdigest()


def source(folder, rel):
    if not isinstance(rel, str) or not SAFE.fullmatch(rel):
        raise ValueError(f"unsafe video path: {rel!r}")
    root = (folder / "media").resolve()
    path = folder / rel
    if path.is_symlink() or not path.is_file() or path.resolve().parent != root:
        raise ValueError(f"missing or unsafe video: {rel}")
    return path


def verify(path):
    job = subprocess.run(["ffprobe", "-v", "error", "-show_entries",
                          "format_tags:stream_tags:stream=codec_type", "-of", "json", str(path)],
                         capture_output=True, text=True, check=True)
    doc = json.loads(job.stdout)
    streams = doc.get("streams", [])
    if not any(s.get("codec_type") == "video" for s in streams):
        raise ValueError(f"no video stream: {path.name}")
    tags = list(doc.get("format", {}).get("tags", {}))
    for s in streams:
        tags.extend(s.get("tags", {}))
    if any(any(x in k.lower() for x in ("location", "gps", "iso6709")) for k in tags):
        raise ValueError(f"location metadata: {path.name}")


def plan(folders, approved_reels=()):
    assets = {}
    seen_sports = set()
    found_reels = set()

    def add(path, albums):
        h = digest(path)
        if h not in assets:
            verify(path)
            assets[h] = {"source": path, "filename": f"klip-{h}.mp4",
                         "sha256": h, "bytes": path.stat().st_size, "albums": set()}
        assets[h]["albums"].update(albums)

    for folder in folders:
        doc = json.loads((folder / "collection.json").read_text())
        sport = doc.get("sport")
        if doc.get("version") != "klip-site-collection-v1" or sport not in SPORTS or sport in seen_sports:
            raise ValueError("expected one supported v1 collection per sport")
        seen_sports.add(sport)
        title = SPORTS[sport]
        categories = set(doc["taxonomy"]["categories"])
        for c in doc["clips"]:
            if c.get("sport") != sport or c.get("labelSource") != "owner":
                raise ValueError("clip sport or owner label provenance invalid")
            if c.get("failure") or c.get("purpose") not in ("highlight", "keep"):
                continue
            labels = c.get("labels", [])
            if not set(labels) <= categories:
                raise ValueError("unknown owner category")
            albums = {f"Klip | {title} | All encounters"}
            albums.update(f"Klip | {title} | {label.replace('_', ' ').title()}" for label in labels)
            if c.get("best") or (c.get("stars") or 0) >= 4:
                albums.add(f"Klip | {title} | Best moments")
            add(source(folder, c["video"]), albums)
            # Full sequences and reels may contain additional unreviewed frames.
            # Only stage the exact kept clips automatically.
        if doc.get("reel"):
            reel = source(folder, doc["reel"]["video"])
            h = digest(reel)
            if h in approved_reels:
                add(reel, {f"Klip | {title} | Highlight reels"})
                found_reels.add(h)
    if set(approved_reels) != found_reels:
        raise ValueError("approved reel digest not found in supplied collections")
    return assets


def write(assets, out):
    if not assets:
        raise ValueError("no eligible clips; no upload package written")
    out.mkdir(parents=True, exist_ok=True)
    media = out / "videos"
    media.mkdir(exist_ok=True)
    rows = []
    for h, a in sorted(assets.items()):
        dest = media / a["filename"]
        if dest.is_symlink():
            raise ValueError("refusing symlink in output")
        if not dest.exists():
            tmp = dest.with_suffix(".partial")
            if tmp.exists() or tmp.is_symlink():
                raise ValueError("existing partial file; inspect and remove manually")
            shutil.copyfile(a["source"], tmp)
            if digest(tmp) != h:
                raise ValueError("source changed during copy")
            tmp.replace(dest)
        if digest(dest) != h:
            raise ValueError("existing staging file has incorrect content")
        rows.append({k: a[k] for k in ("filename", "sha256", "bytes")} |
                    {"albums": sorted(a["albums"])})
    manifest = {"version": "klip-album-upload-plan-v1", "uploaded": False,
                "videos": rows, "reviewRequired": True}
    for name, body in [("upload-plan.json", json.dumps(manifest, indent=2) + "\n")]:
        tmp = out / (name + ".tmp")
        if tmp.is_symlink():
            raise ValueError("refusing output symlink")
        tmp.write_text(body)
        tmp.replace(out / name)
    with (out / "album-membership.csv").open("w", newline="") as f:
        w = csv.writer(f)
        w.writerow(["album", "filename"])
        for row in rows:
            for album in row["albums"]:
                w.writerow([album, row["filename"]])
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--collection", type=Path, action="append", required=True)
    p.add_argument("--out", type=Path, required=True)
    p.add_argument("--dry-run", action="store_true")
    p.add_argument("--approve-reel-sha256", action="append", default=[],
                   help="exact SHA-256 of a separately watched and approved compilation")
    a = p.parse_args()
    assets = plan(a.collection, a.approve_reel_sha256)
    if not a.dry_run:
        write(assets, a.out)
    print(json.dumps({"videos": len(assets),
                      "albums": sorted({album for v in assets.values() for album in v["albums"]}),
                      "bytes": sum(v["bytes"] for v in assets.values()),
                      "uploaded": False, "dryRun": a.dry_run}, indent=2))


if __name__ == "__main__":
    main()

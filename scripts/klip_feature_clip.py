#!/usr/bin/env python3
"""Cut a featured clip from any video (phone footage included) by a written recipe.

A recipe names the source by SHA-256 and lists the segments to keep, each with a crop box
that frames the subject and leaves out what should not be shown (other people, hands, the
boat). Segments are joined with a short crossfade, optionally slowed (60 fps sources play
smoothly at half speed), HDR (HLG / Dolby Vision from iPhones) is tone-mapped to SDR, and
all metadata (GPS included) and audio are removed. Output: <name>.mp4, <name>.jpg and
<name>.json with the recipe, source hash and output hashes.

    $PY scripts/klip_feature_clip.py --recipe docs/feature-recipes/blue-whale-los-cabos.json \\
        --source ~/Downloads/IMG_90011.MOV --out ~/Klip/features

The source must match the recipe's SHA-256; originals are only read.
"""
from __future__ import annotations

import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

VERSION = "klip-feature-recipe-v1"
HDR_TO_SDR = ("zscale=t=linear:npl=203,format=gbrpf32le,zscale=p=bt709,"
              "tonemap=tonemap=hable:desat=0,zscale=t=bt709:m=bt709:r=tv,format=yuv420p")


def file_sha256(path: Path) -> str:
    h = sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def is_hdr(path: Path) -> bool:
    job = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=color_transfer", "-of", "csv=p=0", str(path)],
                         capture_output=True, text=True, check=False)
    # csv output can carry a trailing separator from side data ("arib-std-b67,")
    return any(t in job.stdout for t in ("arib-std-b67", "smpte2084"))


def check(recipe: dict) -> list[str]:
    out = []
    if recipe.get("version") != VERSION:
        out.append(f"version must be {VERSION}")
    segs = recipe.get("segments") or []
    if not segs:
        out.append("at least one segment")
    for i, s in enumerate(segs):
        if not 0 <= s["startS"] < s["endS"]:
            out.append(f"segment {i}: start must be before end")
        x, y, w, h = s.get("crop", [0, 0, 1, 1])
        if not (0 <= x and 0 <= y and w > 0 and h > 0 and x + w <= 1.0001 and y + h <= 1.0001):
            out.append(f"segment {i}: crop must be inside the frame (fractions x, y, w, h)")
    fade = recipe.get("crossfadeS", 0.3)
    if any(s["endS"] - s["startS"] <= fade for s in segs[1:]) or (
            len(segs) > 1 and segs[0]["endS"] - segs[0]["startS"] <= fade):
        out.append("every segment must be longer than the crossfade")
    return out


def filtergraph(recipe: dict, hdr: bool) -> tuple[str, float]:
    """The ffmpeg filter graph and the output duration in seconds."""
    speed = recipe.get("speed", 1.0)
    width = recipe.get("width", 1920)
    fps = recipe.get("fps", 30)
    fade = recipe.get("crossfadeS", 0.3) / speed
    segs = recipe["segments"]
    head = f"[0:v]{HDR_TO_SDR + ',' if hdr else ''}split={len(segs)}" + "".join(
        f"[s{i}]" for i in range(len(segs)))
    parts = [head]
    for i, s in enumerate(segs):
        x, y, w, h = s.get("crop", [0, 0, 1, 1])
        parts.append(f"[s{i}]trim={s['startS']}:{s['endS']},setpts=(PTS-STARTPTS)/{speed},"
                     f"crop=iw*{w}:ih*{h}:iw*{x}:ih*{y},scale={width}:-2:flags=lanczos,"
                     f"setsar=1,fps={fps}[c{i}]")
    label, length = "c0", (segs[0]["endS"] - segs[0]["startS"]) / speed
    for i in range(1, len(segs)):
        offset = length - fade
        parts.append(f"[{label}][c{i}]xfade=transition=fade:duration={fade:.3f}:"
                     f"offset={offset:.3f}[x{i}]")
        label = f"x{i}"
        length = offset + (segs[i]["endS"] - segs[i]["startS"]) / speed
    parts.append(f"[{label}]format=yuv420p[v]")
    return ";".join(parts), round(length, 3)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--recipe", type=Path, required=True)
    ap.add_argument("--source", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--preset", default="slow")
    args = ap.parse_args(argv)
    recipe = json.loads(args.recipe.read_text(encoding="utf-8"))
    problems = check(recipe)
    if problems:
        print("recipe: " + "; ".join(problems), file=sys.stderr)
        return 2
    src = args.source.expanduser()
    if file_sha256(src) != recipe["source"]["sha256"]:
        print(f"{src.name} is not the recipe's source (SHA-256 differs)", file=sys.stderr)
        return 2
    hdr = is_hdr(src)
    graph, seconds = filtergraph(recipe, hdr)
    name = recipe["name"]
    out = args.out.expanduser()
    out.mkdir(parents=True, exist_ok=True)
    video, poster = out / f"{name}.mp4", out / f"{name}.jpg"
    partial = out / f"{name}.partial.mp4"
    rate = recipe.get("maxrateKbps", 6000)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-i", str(src),
                    "-filter_complex", graph, "-map", "[v]", "-an", "-sn", "-dn",
                    "-map_metadata", "-1", "-map_chapters", "-1", "-c:v", "libx264",
                    "-preset", args.preset, "-crf", str(recipe.get("crf", 24)),
                    "-maxrate", f"{rate}k", "-bufsize", f"{rate * 2}k", "-profile:v", "high",
                    "-pix_fmt", "yuv420p", "-movflags", "+faststart", "-y", str(partial)], check=True)
    partial.replace(video)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-nostdin", "-ss",
                    str(recipe.get("posterS", seconds / 3)), "-i", str(video), "-frames:v", "1",
                    "-q:v", "2", "-y", str(poster)], check=True)
    record = {"version": VERSION, "recipe": recipe, "sourceSha256": recipe["source"]["sha256"],
              "hdrToneMapped": hdr, "durationS": seconds,
              "files": {p.name: {"bytes": p.stat().st_size, "sha256": file_sha256(p)}
                        for p in (video, poster)}}
    (out / f"{name}.json").write_text(json.dumps(record, indent=2), encoding="utf-8")
    print(json.dumps({"video": str(video), "poster": str(poster), "durationS": seconds,
                      "hdrToneMapped": hdr}, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

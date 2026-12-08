"""Snorkeling, animal by animal: the owner's best clip of each animal, and where to look next.

The owner's ticks are the only animal labels treated as true. For footage he has not judged,
the verifier's species (if it was asked and saw an animal) or else the search's top concept
is a guess that only decides which section a clip is shown in; the page says so, and he
ticks what he actually sees.
"""
from __future__ import annotations

from .highlight_library import SAME_MOMENT

VERSION = "klip-snorkel-animals-v1"

# Owner tick -> animal. "fish" gathers reef fish (needlefish, angelfish, schools).
ANIMALS = {"manta_ray": "manta_ray", "eagle_ray": "eagle_ray", "stingray": "stingray",
           "shark": "shark", "sea_turtle": "sea_turtle", "dolphin": "dolphin",
           "octopus": "octopus", "eel": "eel", "needlefish": "fish", "fish_school": "fish", "other_animal": "fish"}
ORDER = ("manta_ray", "eagle_ray", "stingray", "ray", "shark", "sea_turtle", "dolphin", "octopus",
         "eel", "fish")
NAMES = {"manta_ray": "Manta ray", "eagle_ray": "Eagle ray", "stingray": "Stingray",
         "ray": "Rays, species unsure",
         "shark": "Shark", "sea_turtle": "Sea turtle", "dolphin": "Dolphin",
         "octopus": "Octopus", "eel": "Eel", "fish": "Fish and reef life"}
OWNER_TIERS = ("owner_best", "owner_keep", "owner_maybe")
RAYS = ("manta_ray", "eagle_ray", "stingray")


def animals_of(ticks) -> list[str]:
    """The animals a moment shows, from the owner's ticks. "Another animal" counts as reef fish
    only when no other animal is ticked: beside a shark it is more likely a remora or the
    shark's company than a fish worth its own place."""
    ticks = list(ticks or [])
    named = [t for t in ticks if t in ANIMALS and t != "other_animal"]
    out = []
    for t in ticks:
        if t == "other_animal" and named:
            continue
        a = ANIMALS.get(t)
        if a and a not in out:
            out.append(a)
    return out


def _overlaps(a: dict, b: dict) -> bool:
    inter = min(a["endMs"], b["endMs"]) - max(a["startMs"], b["startMs"])
    shorter = min(a["endMs"] - a["startMs"], b["endMs"] - b["startMs"])
    return a["sourceSha256"] == b["sourceSha256"] and shorter > 0 and inter / shorter >= SAME_MOMENT


def pick_rank(m: dict) -> tuple:
    """Owner picks, best first: starred best, then rating, then kept over maybe."""
    return (m["tier"] != "owner_best", -(m.get("stars") or 0), OWNER_TIERS.index(m["tier"]),
            m["sourceSha256"], m["startMs"])


def guess(candidate: dict, result: dict | None) -> tuple[str | None, str]:
    """(animal, where the guess came from) for a search proposal; None if the verifier saw no
    animal in it."""
    search = ANIMALS.get(candidate.get("top") or "")
    if result and result.get("status") in ("accepted", "repaired"):
        animal = result.get("animal")
        if animal == "no_animal":
            return None, "verifier"
        # On the owner's own clips the verifier's "stingray" also covered eagle rays and
        # mantas, so a ray the search and verifier name differently is only "a ray".
        if animal in RAYS and search in RAYS and animal != search:
            return "ray", "search and verifier disagree"
        if ANIMALS.get(animal or ""):
            return ANIMALS[animal], "verifier"
    return search, "search"


def best_by_animal(library: dict, *, sport: str = "snorkeling", per_animal: int = 3,
                   purposes=("highlight", "keep"), min_stars: float | None = None) -> dict[str, list[dict]]:
    """animal -> the owner's best moments showing it (by his ticks), best first. A moment that
    shows two animals counts for both. per_animal=0 keeps every one; min_stars drops rated
    moments below it (a starred best always stays)."""
    out: dict[str, list[dict]] = {}
    rows = [m for m in library["moments"] if m["tier"] in OWNER_TIERS
            and m.get("sport") == sport and not m["conflict"]
            and m.get("purpose") in purposes and "bad_footage" not in (m.get("what") or [])
            and (not min_stars or m["tier"] == "owner_best" or (m.get("stars") or 0) >= min_stars)]
    for m in sorted(rows, key=pick_rank):
        for a in animals_of(m.get("what")):
            shown = out.setdefault(a, [])
            if not per_animal or len(shown) < per_animal:
                shown.append(m)
    return {a: out[a] for a in ORDER if out.get(a)}


def hunt(library: dict, candidates: list[dict], results: dict[str, dict], *,
         sport: str = "snorkeling", fresh_per_animal: int = 6, picks_per_animal: int = 3) -> dict:
    """Per animal: the owner's current best picks (for reference and re-trimming) and the
    strongest search proposals he has not judged yet, so the best clip of each animal can be
    found. A proposal counts as judged if it is the same moment as anything he kept, maybe'd
    or skipped. Ranked: verifier saw an animal clearly, then the search's score."""
    judged = [m for m in library["moments"] if m["tier"] in OWNER_TIERS]
    judged += library.get("excluded") or []          # skipped: also seen
    picks = best_by_animal(library, sport=sport, per_animal=picks_per_animal,
                           purposes=("highlight", "keep", "memory", "maybe"))
    fresh: dict[str, list[dict]] = {}
    pool = []
    for c in candidates:
        if c.get("kind") != "animal" or c.get("sport") != sport:
            continue
        if any(_overlaps(c, j) for j in judged):
            continue
        r = results.get(c["id"])
        animal, source = guess(c, r)
        if animal is None:
            continue
        clear = bool(r and r.get("verdict") == "verified")
        pool.append(({**c, "animal": animal, "guessFrom": source,
                      "verdict": (r or {}).get("verdict")}, (not clear, -c.get("score", 0))))
    placed: list[dict] = []        # a clip is shown once, under its strongest guess
    for c, _ in sorted(pool, key=lambda p: p[1]):
        if any(_overlaps(c, x) for x in placed):
            continue
        placed.append(c)
        rows = fresh.setdefault(c["animal"], [])
        if len(rows) < fresh_per_animal:
            rows.append(c)
    sections = []
    for a in ORDER:
        if picks.get(a) or fresh.get(a):
            sections.append({"animal": a, "name": NAMES[a], "picks": picks.get(a, []),
                             "fresh": fresh.get(a, [])})
    return {"version": VERSION, "sport": sport, "sections": sections,
            "counts": {s["animal"]: {"picks": len(s["picks"]), "fresh": len(s["fresh"])}
                       for s in sections}}

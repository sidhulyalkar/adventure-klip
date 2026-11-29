"""Notes on each animal clip: what a local vision model sees in it, and reference facts about
the species.

Two kinds of text, never mixed:
  * a model's description of one clip (animals, count, behaviour, apparent size and life
    stage, setting). It is a guess about the footage, stored with its model, frames and
    prompt version, shown as "check it", and never used as an owner label;
  * curated reference facts per animal group, written once and the same for every clip. They
    say what the group usually is in shallow tropical water and how to tell its age and
    behaviour, not what this clip shows.

Where and when come only from the outing roster and the recording's date: the camera clock
is not local time, so no time of day is given.
"""
from __future__ import annotations

from pathlib import Path
import re

VERSION = "klip-animal-notes-v1"
FRAMES = 8

BEHAVIOURS = ("cruising", "feeding", "resting_on_bottom", "at_cleaning_station",
              "in_a_group_or_school", "approaching_the_camera", "following_or_circling",
              "moving_away", "hunting", "surfacing_to_breathe", "unclear")
SIZES = ("smaller_than_a_hand", "hand_to_arm_length", "arm_length_to_half_a_person",
         "about_a_person", "bigger_than_a_person", "unclear")
STAGES = ("juvenile", "subadult", "adult", "unclear")
SIZE_BASIS = ("person_in_frame", "known_object_in_frame", "no_size_reference")
SETTINGS = ("sandy_lagoon_floor", "coral_reef", "seagrass", "open_blue_water",
            "near_the_surface", "unclear")
GROUPS = ("manta_ray", "eagle_ray", "stingray", "shark", "sea_turtle", "dolphin", "octopus",
          "eel", "fish", "other", "none")

# Reference facts per animal group (see the module docstring). Kept short and general.
FACTS = {
    "manta_ray": {
        "name": "Manta ray",
        "likely": "In shallow lagoons and at reef cleaning stations this is usually the reef "
                  "manta (Mobula alfredi); the larger oceanic manta (M. birostris) is more often "
                  "seen offshore.",
        "recognize": "A huge, diamond-shaped ray with two head fins (cephalic lobes) beside a "
                     "wide, forward-facing mouth, and no stinging barb.",
        "age": "Pups are born already well over a metre across and grow slowly for years "
               "before maturing; without a person nearby for scale, age is hard to judge.",
        "behaviour": "Unrolled head fins and a wide-open mouth mean it is filter-feeding on "
                     "plankton; hovering over one spot of reef usually means a cleaning station, "
                     "where small wrasse pick off parasites.",
        "unique": ["The spot pattern on its belly is unique to each manta and is used to "
                   "identify individuals, like a fingerprint.",
                   "Mantas have one of the largest brains for their body size of any fish.",
                   "They reproduce slowly, usually one pup every few years, which is why they "
                   "are protected in many places.",
                   "Their skin carries a protective mucus layer, which is why encounter "
                   "guidelines ask swimmers not to touch them."],
    },
    "eagle_ray": {
        "name": "Spotted eagle ray",
        "likely": "In the Indo-Pacific this is usually the ocellated (spotted) eagle ray "
                  "(Aetobatus ocellatus).",
        "recognize": "A dark back covered in white spots or rings, a pointed, duck-bill snout, "
                     "and a very long, thin tail.",
        "age": "Adults can reach about three metres across; smaller ones in shallow water are "
               "often young.",
        "behaviour": "They often 'fly' through open water in pairs or groups, and dig in the "
                     "sand with their snout when feeding.",
        "unique": ["They crush clams, snails and crabs with flat, plate-like teeth.",
                   "Eagle rays sometimes leap clear of the water.",
                   "Each spotted back pattern differs, so individuals can be told apart."],
    },
    "stingray": {
        "name": "Stingray",
        "likely": "Sandy lagoons in the tropical Pacific are home to whiprays such as the pink "
                  "whipray (Pateobatis fai).",
        "recognize": "A flat, round or diamond body that rests on or glides just over the sand, "
                     "eyes on top, and a long tail with a defensive barb.",
        "age": "Size is the main clue; young ones stay in shallow, sheltered water.",
        "behaviour": "Resting on the sand, often half buried, is normal; gliding toward people "
                     "usually means the rays are used to being fed at that spot.",
        "unique": ["They find prey buried in the sand with electroreceptors that sense the "
                   "tiny electric fields of living animals.",
                   "Openings behind the eyes (spiracles) let them breathe while lying on or "
                   "under the sand.",
                   "The barb is for defence, not attack: rays strike only when stepped on or "
                   "pinned."],
    },
    "shark": {
        "name": "Reef shark",
        "likely": "In shallow tropical lagoons the usual sharks are blacktip reef sharks "
                  "(black-tipped fins) and whitetip reef sharks (white-tipped fins); sicklefin "
                  "lemon sharks are larger and yellowish-brown.",
        "recognize": "Check the fin tips: black on a blacktip reef shark, white on a whitetip.",
        "age": "Blacktip reef sharks rarely pass about 1.6 metres; small ones in very shallow "
               "water are usually juveniles, which use lagoons as nurseries.",
        "behaviour": "Slow cruising and circling is normal patrolling; reef sharks are usually "
                     "wary of swimmers and keep their distance.",
        "unique": ["Sharks sense vibrations with their lateral line and electric fields with "
                   "pores on the snout.",
                   "They replace teeth continuously, row after row, throughout their lives."],
    },
    "sea_turtle": {
        "name": "Sea turtle",
        "likely": "The common reef turtles are the green turtle (rounded face, smooth shell, "
                  "grazes on algae and seagrass) and the hawksbill (hawk-like beak, overlapping "
                  "shell plates, eats sponges).",
        "recognize": "Look at the beak: blunt and rounded for a green turtle, narrow and pointed "
                     "for a hawksbill.",
        "age": "Hatchlings spend their first years drifting in the open ocean, then settle on "
               "coastal feeding grounds as juveniles; turtles take decades to mature, and "
               "adults have shells around a metre long.",
        "behaviour": "Grazing on the bottom, resting under ledges and rising to breathe are all "
                     "normal; a resting turtle can stay down for a long time.",
        "unique": ["Green turtles are named for the green colour of their fat, from their "
                   "plant diet, not their shell.",
                   "Females return to nest on the beaches where they hatched.",
                   "International trade in every sea turtle species is banned."],
    },
    "dolphin": {
        "name": "Dolphin",
        "likely": "In tropical Pacific lagoons and passes these are usually spinner dolphins.",
        "recognize": "A slender dolphin with a long, thin beak, usually in a group.",
        "age": "Calves swim tight against their mother's side.",
        "behaviour": "Spinner dolphins feed offshore at night and rest in sheltered bays by day, "
                     "so slow, quiet groups are often resting.",
        "unique": ["They are named for their spinning leaps out of the water.",
                   "Dolphins find prey and navigate by echolocation."],
    },
    "octopus": {
        "name": "Octopus",
        "likely": "On shallow Indo-Pacific reefs the one seen by day is usually the day octopus "
                  "(Octopus cyanea).",
        "recognize": "A soft body that changes colour and texture in seconds, often in a den "
                     "among rocks.",
        "age": "Octopuses live only about a year or two.",
        "behaviour": "Flashing colours or a raised posture often means it has noticed you.",
        "unique": ["They change colour with skin cells called chromatophores.",
                   "An octopus has three hearts and blue, copper-based blood."],
    },
    "eel": {
        "name": "Moray eel",
        "likely": "Usually a moray eel hiding in a crevice.",
        "recognize": "A long, scaleless body with only its head out of a hole in the reef.",
        "age": "Size is the main clue.",
        "behaviour": "Opening and closing the mouth is breathing, pumping water over the gills, "
                     "not a threat.",
        "unique": ["Morays have a second set of jaws in the throat that pull prey in."],
    },
    "fish": {
        "name": "Fish and reef life",
        "likely": "Reef fish such as needlefish, angelfish, butterflyfish and schools of "
                  "smaller fish.",
        "recognize": "Needlefish are long and silvery with beak-like jaws, near the surface; "
                     "angelfish are deep-bodied with bright patterns.",
        "age": "Some reef fish look completely different as juveniles, such as many "
               "angelfish, whose young have their own colours and patterns.",
        "behaviour": "A tight, turning school confuses predators; fish that hold one spot on the "
                     "reef are often guarding territory.",
        "unique": ["Schooling fish keep their spacing with the lateral line, a row of "
                   "pressure-sensing organs along each side."],
    },
}
NAMES = {k: v["name"] for k, v in FACTS.items()}

# Extra lines shown only when the outing roster places the outing in that region.
REGIONS = {
    "French Polynesia": {
        "words": ("polynesia", "moorea", "mo'orea", "bora", "tahiti", "tikehau", "rangiroa",
                  "fakarava", "huahine", "raiatea"),
        "facts": {
            "shark": "French Polynesia is a shark sanctuary: all its sharks are protected.",
            "manta_ray": "Bora Bora's lagoon is known for reef mantas visiting cleaning "
                         "stations.",
            "stingray": "Mo'orea's lagoon sandbars are known for pink whiprays and blacktip "
                        "reef sharks that come up to snorkelers.",
        },
    },
}


def regional(animal: str, place_text: str) -> list[str]:
    text = (place_text or "").lower()
    return [r["facts"][animal] for name, r in REGIONS.items()
            if animal in r["facts"] and any(w in text for w in r["words"])]


def schema(n: int) -> dict:
    return {"type": "object", "additionalProperties": False,
            "required": ["animal", "otherAnimal", "count", "behaviour", "behaviourNote",
                         "size", "sizeBasis", "lifeStage", "lifeStageReason", "setting",
                         "visibleFeatures", "description"],
            "properties": {
                "animal": {"type": "string", "enum": list(GROUPS)},
                "otherAnimal": {"type": "string", "maxLength": 40},
                "count": {"type": "integer", "minimum": 0, "maximum": 50},
                "behaviour": {"type": "string", "enum": list(BEHAVIOURS)},
                "behaviourNote": {"type": "string", "maxLength": 160},
                "size": {"type": "string", "enum": list(SIZES)},
                "sizeBasis": {"type": "string", "enum": list(SIZE_BASIS)},
                "lifeStage": {"type": "string", "enum": list(STAGES)},
                "lifeStageReason": {"type": "string", "maxLength": 160},
                "setting": {"type": "string", "enum": list(SETTINGS)},
                "visibleFeatures": {"type": "string", "maxLength": 200},
                "description": {"type": "string", "maxLength": 400}}}


def prompt(stamps_ms: list[int], length_ms: int, owner_said: list[str]) -> str:
    listing = ", ".join(f"frame {i} at {t / 1000:.1f}s" for i, t in enumerate(stamps_ms, 1))
    told = (f"The person who filmed it says it shows: {', '.join(owner_said)}. Describe that "
            "animal.\n" if owner_said else "")
    return (
        f"These are {len(stamps_ms)} frames, in time order, from one {length_ms / 1000:.0f}-"
        f"second clip filmed by a snorkeler's underwater camera: {listing}.\n{told}"
        "Answer only from what is visible.\n"
        "animal: the main animal (fish = reef fish or a school; other = name it in "
        "otherAnimal; none if no animal). count: how many are visible at once.\n"
        "behaviour: what it is doing, and behaviourNote: one short sentence on how it moves.\n"
        "size: its size compared with a person; sizeBasis: what you compared it with. If no "
        "person or known object is in frame, size and lifeStage must be unclear.\n"
        "lifeStage and lifeStageReason: juvenile, subadult or adult only if size or markings "
        "show it.\n"
        "setting: where it is. visibleFeatures: the marks you can see that identify it "
        "(spots, fin tips, head fins, beak shape).\n"
        "description: two or three plain sentences about the animal and what happens in the "
        "clip. Do not mention touching, holding or feeding by people, the camera wearer's body, "
        "or the time of day.")


def check(a: dict, n: int) -> list[str]:
    out = []
    if a.get("sizeBasis") == "no_size_reference":
        if a.get("size") != "unclear":
            out.append("without a size reference, size must be unclear")
        if a.get("lifeStage") not in ("unclear", None):
            out.append("without a size reference, lifeStage must be unclear")
    if a.get("animal") == "none" and a.get("count"):
        out.append("none must have count 0")
    if a.get("animal") not in ("none", None) and not a.get("count"):
        out.append("an animal needs a count of at least 1")
    if a.get("animal") == "other" and not (a.get("otherAnimal") or "").strip():
        out.append("other must name the animal in otherAnimal")
    text = " ".join(str(a.get(k) or "") for k in ("description", "behaviourNote")).lower()
    for word in sorted(set(_BANNED.findall(text))):
        out.append(f"description must not mention '{word}'")
    return out


# Contact, the wearer's hands and the time of day: the things earlier descriptions invented.
_BANNED = re.compile(r"\b(touch\w*|pet|pets|petted|petting|stroke[sd]?|stroking|hold\w*|"
                     r"hand|hands|morning|evening|afternoon|sunset|sunrise)\b")


def key(item: dict) -> str:
    return f'{item["sourceSha256"][:16]}-{item["startMs"]}-{item["endMs"]}'


def ask(item: dict, images: list[str], stamps_ms: list[int], length_ms: int, *, model: str,
        owner_said: list[str], transport=None, timeout: int = 300) -> dict:
    from .story_harness import call_json
    n = len(stamps_ms)
    messages = [{"role": "user", "content": prompt(stamps_ms, length_ms, owner_said),
                 "images": images}]
    rec = call_json(model, messages, schema=schema(n), check=lambda a: check(a, n),
                    transport=transport, timeout=timeout, output_budget=700)
    ok = rec["status"] in ("accepted", "repaired")
    return {"version": VERSION, "key": key(item), "sourceSha256": item["sourceSha256"],
            "startMs": item["startMs"], "endMs": item["endMs"], "frameTimesMs": stamps_ms,
            "ownerSaid": owner_said, "model": model, "status": rec["status"],
            "violations": rec.get("violations", []), "usage": rec.get("usage"),
            "answer": rec.get("result") if ok else None, "isModelOutputNotOwnerJudgment": True}


def where_when(item: dict, titles: dict) -> str | None:
    """The outing's title, place and trip from the roster, or None if the roster has none
    (the date is already on every clip)."""
    t = titles.get(item.get("outing") or "") or {}
    place = ", ".join(x for x in (t.get("title"), t.get("place"), t.get("trip")) if x)
    return f"Where: {place}" if place else None


def notes_folder(home: Path, model: str) -> Path:
    slug = "".join(ch if ch.isalnum() or ch in ".-" else "_" for ch in model)
    return Path(home) / "notes" / slug


HUMAN = {"at_cleaning_station": "at a cleaning station", "in_a_group_or_school": "in a group",
         "approaching_the_camera": "coming toward the camera",
         "following_or_circling": "following or circling", "resting_on_bottom": "resting on the bottom",
         "surfacing_to_breathe": "surfacing to breathe", "moving_away": "moving away"}


def human(word: str | None) -> str:
    return HUMAN.get(word or "", (word or "").replace("_", " "))

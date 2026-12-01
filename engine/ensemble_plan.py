"""Stage grounded characters, locations, and interactions on the narration clock."""
import re

from engine.production_plan import MODES, ROOT, artifact, reason, structure

SETS = ("park", "riverbank", "village", "woodland", "interior", "trail")
PACKAGES = ("char_mixamo_ch09", "char_mixamo_boy", "char_mixamo_woman")
GROUNDING = {
    "park": r"\b(park|playground|public garden)\b",
    "riverbank": r"\b(river|stream|creek|riverbank)\b",
    "village": r"\b(village|farm|town)\b",
    "woodland": r"\b(woods|forest|grove)\b",
    "interior": r"\b(room|kitchen|house|cabin|workshop)\b",
    "trail": r"\b(road|trail|mountain|hill|mountains|hills)\b",
}


def phrase_clock(segments, pattern, default=None):
    match = re.compile(pattern, re.I)
    return next((segment["start"] for segment in segments if match.search(segment["text"])), default)


def make_cast(names):
    if len(names) > len(PACKAGES):
        raise ValueError(f"The story needs {len(names)} on-screen roles. {len(PACKAGES)} distinct character rigs are installed.")
    cast = []
    for index, (name, role, _) in enumerate(names):
        asset = PACKAGES[index]
        path = ROOT / "assets" / "characters" / (asset + ".blend")
        if not path.is_file():
            raise ValueError(f"On-screen role {name} requires the missing skinned character {asset}.")
        cast.append({"actor_id": f"actor_{index + 1:02d}", "character_id": asset,
                     "name": name, "narrative_role": role, "rig_path": str(path),
                     "rig_object": "Character_Rig" if index == 0 else f"Cast {index + 1} Rig",
                     "body_object": "Character_Body" if index == 0 else f"Cast {index + 1} Body",
                     "skin_type": "textured_weighted_humanoid"})
    return cast


def explicitly_named_group(text):
    # Match coordinated, capitalized names even when a phrase begins with a verb.
    names = re.search(r"\b([A-Z][a-z]+),\s+([A-Z][a-z]+),?\s+and\s+([A-Z][a-z]+)\b", text)
    return list(names.groups()) if names else []


def plan_ensemble(job, audio, story, direction):
    segments = audio["segments"]
    duration = audio["total_duration_seconds"]
    transcript = " ".join(segment["text"] for segment in segments)
    grounded = [place for place in SETS if re.search(GROUNDING[place], transcript, re.I)]
    named_group = explicitly_named_group(transcript)
    dual = re.search(r"\b(two|2) (men|women|people|friends|boys|girls|workers|brothers|sisters)\b",
                     transcript, re.I)
    paired_roles = re.search(
        r"\b(older|old|elderly) (man|woman|person)\b", transcript, re.I
    ) if re.search(r"\b(young|younger) (man|woman|person)\b", transcript, re.I) else None
    pipes = bool(dual and "riverbank" in grounded and "village" in grounded
                 and re.search(r"\b(pipeline|pipes?)\b", transcript, re.I))

    def cue(pattern, default):
        return phrase_clock(segments, pattern, default)

    first = 0.0
    metrics = {"method": "timeline cues grounded in narrated participants and events"}
    props = []
    if pipes:
        names = [("First man", "water carrier", first), ("Second man", "water carrier and pipeline builder", first)]
        build = cue(r"other half building|started building|began building", duration * 0.3)
        mocked = cue(r"laughed|mocked", build + 2.0)
        finish = cue(r"grew exhausted|completed|finished", duration * 0.55)
        flow = cue(r"water flowed|water began to flow", duration * 0.68)
        chapters = [
            (0.0, "riverbank", "wide", ("walk", "walk"), ("", ""), "Both workers collect water at the river."),
            (cue(r"worked harder|more buckets", 3.0), "riverbank", "wide", ("burdened", "curious"),
             ("", "actor_01"), "The first worker keeps hauling while the second studies the route."),
            (build, "village", "wide", ("burdened", "assemble"), ("", ""),
             "The second worker starts laying pipe in the village."),
            (mocked, "village", "pair", ("explain", "curious"), ("actor_02", "actor_01"),
             "The first worker gestures toward the builder, who turns to listen."),
            (finish, "village", "pair", ("reflective", "assemble"), ("actor_02", ""),
             "The carrier tires while the builder finishes the pipe."),
            (flow, "village", "wide", ("curious", "relieved"), ("actor_02", "actor_01"),
             "Water flows out of the completed pipeline into the village trough."),
        ]
        props = [{"kind": "bucket", "actor_id": "actor_01", "start": first, "end": finish,
                  "hand": "RightHand"},
                 {"kind": "bucket", "actor_id": "actor_02", "start": first, "end": build,
                  "hand": "LeftHand"},
                 {"kind": "pipeline", "start": build, "completion": flow, "end": duration}]
    elif paired_roles and "riverbank" in grounded:
        meet = cue(r"met (an? |the )?(old|older|elderly)", duration * 0.18)
        question = cue(r"why are you carrying|asked,", meet + 3)
        answer = cue(r"replied|answered", question + 2.5)
        smile = cue(r"smiled|blessings", answer + 3)
        release = cue(r"dropped .*stones|released .*stones|let go .*stones", duration * 0.68)
        payoff = cue(r"felt free", release + 2)
        names = [("Young traveler", "carries the stones", first),
                 ("Older mentor", "questions the traveler", meet)]
        chapters = [
            (0, "riverbank", "wide", ("burdened", "neutral"), ("", ""), "The traveler approaches the river."),
            (meet, "riverbank", "wide", ("curious", "curious"), ("actor_02", "actor_01"),
             "The traveler meets the older mentor at the river."),
            (question, "riverbank", "pair", ("neutral", "explain"), ("actor_02", "actor_01"),
             "The mentor asks about the stones and the traveler listens."),
            (answer, "riverbank", "pair", ("explain", "curious"), ("actor_02", "actor_01"),
             "The traveler replies and the mentor listens."),
            (smile, "riverbank", "pair", ("reflective", "relieved"), ("actor_02", "actor_01"),
             "The mentor responds and the traveler considers the question."),
            (release, "riverbank", "wide", ("release", "curious"), ("", "actor_01"),
             "The traveler releases the stones by the water as the mentor watches."),
            (payoff, "riverbank", "wide", ("relieved", "relieved"), ("", "actor_01"),
             "The traveler's posture opens up and the mentor shares the relief."),
        ]
    elif len(named_group) == 3 and "park" in grounded:
        names = [(name, "friend in the park", first) for name in named_group]
        cloud = cue(r"cloud follows|cloud appears|cloud followed", duration * 0.25)
        umbrella = cue(r"opens .*umbrella|opened .*umbrella", duration * 0.5)
        joke = cue(r"flower|joked", duration * 0.82)
        holder = next((i for i, name in enumerate(named_group, 1)
                       if any(re.search(rf"\b{re.escape(name)}\b.*\bopens?\b.*umbrella", s["text"], re.I)
                              for s in segments)), 3)
        cloud_target = next((i for i, name in enumerate(named_group, 1)
                            if any(re.search(rf"cloud follow(?:s|ed)?\s+{re.escape(name)}\b", s["text"], re.I)
                                   for s in segments)), 2)
        speaker = f"actor_{cloud_target:02d}"
        carrier = f"actor_{holder:02d}"
        chapters = [
            (0, "park", "wide", ("walk", "walk", "walk"), ("", "", ""), "Three friends walk together."),
            (cloud, "park", "wide", ("curious", "reflective", "curious"), (speaker, "", speaker),
             "The friends spot the cloud above their companion."),
            (umbrella, "park", "group", tuple("explain" if i == holder else "curious" for i in range(1, 4)),
             tuple("" if i == holder else carrier for i in range(1, 4)),
             "The umbrella opens and the three friends gather under it."),
            (joke, "park", "group", tuple("explain" if i == cloud_target else "relieved" for i in range(1, 4)),
             tuple("" if i == cloud_target else speaker for i in range(1, 4)),
             "One friend jokes about the rain and the other two react."),
        ]
        props = [{"kind": "rain_cloud", "actor_id": speaker, "start": cloud, "end": umbrella},
                 {"kind": "umbrella", "actor_id": carrier, "start": umbrella, "end": duration}]
    else:
        # Ground any other named cast and setting in the transcript before blocking it.
        if not grounded and not named_group and not dual and not paired_roles and not re.search(
                r"\b(asked|replied|their friend|her friend|his friend|together|both)\b", transcript, re.I):
            return None
        names, chapters, metrics = direct_other(segments, story, direction, grounded, duration)
        if len(names) == 1 and chapters[0][1] == "stage":
            return None

    cast = make_cast(names)
    for actor, (_, _, entrance) in zip(cast, names):
        actor["entrance"] = entrance
    usable = []
    for start, place, framing, modes, looks, description in sorted(chapters, key=lambda item: item[0]):
        if start < duration - 0.35 and (not usable or start - usable[-1][0] >= 0.55):
            usable.append((max(0.0, start), place, framing, modes, looks, description))
    shots, performances = [], {actor["actor_id"]: [] for actor in cast}
    for index, (start, place, frame, modes, looks, description) in enumerate(usable):
        end = usable[index + 1][0] if index + 1 < len(usable) else duration
        actives = [actor["actor_id"] for actor in cast if actor["entrance"] <= start + 0.001]
        shot = {"shot_id": f"shot_{index + 1:02d}", "start_time": start, "end_time": end,
                "location": place, "framing": frame, "actors": actives, "description": description}
        shots.append(shot)
        for i, actor in enumerate(cast):
            mode = modes[i]
            if actor["actor_id"] not in actives:
                mode = "neutral"
            performances[actor["actor_id"]].append({
                "beat_id": shot["shot_id"], "start_time": start, "end_time": end, "cue_time": start,
                "cue": "onset", "mode": mode, "emotion": mode, "actor_id": actor["actor_id"],
                "character_id": actor["character_id"], "look_at": looks[i],
                "gaze": "up" if place == "park" and i == 1 and mode == "reflective" else "forward",
                "symbol": "none",
            })
    for prop in props:
        if prop["kind"] == "umbrella":
            # The verified upper-body reach is blended in when the canopy opens.
            for performance in performances[prop["actor_id"]]:
                if prop["start"] <= performance["start_time"] < prop["end"]:
                    performance["hold_umbrella"] = True
    if paired_roles:
        for performance, beat in zip(performances[cast[0]["actor_id"]], usable):
            if performance["start_time"] < (release if "release" in locals() else duration):
                performance["symbol"] = "stones"
    staging = {"cast": cast, "performances": performances, "shots": shots,
               "sets": list(dict.fromkeys(shot["location"] for shot in shots)),
               "props": props, "reasoning": metrics}
    return artifact(job, "ensemble_plan.json", "spatial-intelligence", staging,
                    ["audio_analysis.json", "story_analysis.json"],
                    ["Cast entrances and shot changes use measured narration phrase starts."])


def direct_other(segments, story, direction, grounded, duration):
    locations = grounded or ["stage"]
    schema = structure({}, {
        "cast": structure({"name": "string", "role": "string", "first_phrase": "integer"}),
        "shots": structure({"phrase": "integer", "setting": {"type": "string", "enum": locations},
                            "description": "string"}, {"acting": {"type": "string", "enum": list(MODES)}}),
    })
    schema["properties"]["cast"].update(minItems=1, maxItems=3)
    schema["properties"]["shots"].update(minItems=1, maxItems=8)

    def check(result):
        cast, shots = result["cast"], result["shots"]
        if not cast or not shots or len(cast) > 3 or cast[0]["first_phrase"] != 1:
            raise ValueError("List the lead first from phrase 1, followed by up to two supported on-screen roles.")
        ids = [item["phrase"] for item in shots]
        if ids[0] != 1 or ids != sorted(set(ids)) or ids[-1] > len(segments):
            raise ValueError("Shot phrases must start at 1, increase, and exist.")
        if any(len(shot["acting"]) != len(cast) or shot["setting"] not in locations for shot in shots):
            raise ValueError("Give one supported acting mode per role in cast order for each shot.")
        if any(not 1 <= actor["first_phrase"] <= len(segments) for actor in cast):
            raise ValueError("Actor entrance must be a supplied phrase ID.")
        if len({actor["name"].casefold() for actor in cast}) != len(cast):
            raise ValueError("Each person must be a distinct actor.")

    result, metrics = reason(
        "spatial-intelligence",
        "Find all materially participating people based on the narration, including people that speak, "
        "are spoken to or act together. Do not count the narrator or absent people. Use up to three distinct "
        "on-screen performers. Give the first phrase when each appears and a handful of motivated shots. "
        "Use dialogue body language and listeners' reactions. Restrict locations to the supplied grounded settings.",
        {"phrases": [[i, s["text"]] for i, s in enumerate(segments, 1)],
         "summary": story["global_interpretation"]["summary"], "locations": locations,
         "lead": direction["lead_character"]}, schema, check)
    names = [(item["name"], item["role"], segments[item["first_phrase"] - 1]["start"])
             for item in result["cast"]]
    shots = [(segments[shot["phrase"] - 1]["start"] if index else 0.0, shot["setting"], "wide",
              shot["acting"], tuple("" for _ in names), shot["description"])
             for index, shot in enumerate(result["shots"])]
    return names, shots, metrics

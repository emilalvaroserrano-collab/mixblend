"""Research a source-backed topic, review the script, then use the audio pipeline."""
from argparse import ArgumentParser
from html.parser import HTMLParser
import os
import re
import subprocess
import sys
from time import perf_counter
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from engine.audio_analyzer import measure_duration
from engine.audio_production import new_job, run_job
from engine.production_plan import ROOT, artifact, read_json, reason, structure
from providers import get_provider

SOURCES = [
    "https://science.nasa.gov/moon/facts/",
    "https://oceanexplorer.noaa.gov/ocean-fact/bioluminescence/",
]


class Paragraphs(HTMLParser):
    def __init__(self):
        super().__init__()
        self.current = None
        self.paragraphs = []

    def handle_starttag(self, tag, attrs):
        if tag == "p":
            self.current = []

    def handle_data(self, data):
        if self.current is not None:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag == "p" and self.current is not None:
            text = " ".join("".join(self.current).split())
            if 90 <= len(text) <= 1500:
                self.paragraphs.append(text)
            self.current = None


def fetch_sources(urls):
    passages, unavailable = {}, []
    for url in urls:
        if urlsplit(url).scheme != "https":
            raise ValueError("Research sources require an HTTPS URL.")
        request = Request(url, headers={"User-Agent": "MixamoStudio/1.0 (source-backed animation research)"})
        try:
            with urlopen(request, timeout=20) as response:
                document = response.read(3_000_001)
                if len(document) > 3_000_000 or response.headers.get_content_type() != "text/html":
                    raise ValueError("Source is not a supported HTML document.")
                parser = Paragraphs()
                parser.feed(document.decode(response.headers.get_content_charset() or "utf-8", "replace"))
                if len(parser.paragraphs) < 2:
                    raise ValueError("Source lacks enough readable passages.")
                for text in dict.fromkeys(parser.paragraphs[:18]):
                    passages[str(len(passages) + 1)] = {"url": response.url, "text": text}
        except (OSError, ValueError) as exc:
            unavailable.append({"url": url, "error": str(exc)})
    if not passages:
        raise ValueError("No primary source could be retrieved.")
    return passages, unavailable


def research(job, topic, urls):
    evidence, unavailable = fetch_sources(urls)
    previous = []
    for path in sorted((ROOT / "jobs").glob("job_auto_*/topic_research.json"))[-12:]:
        if (path.parent / "tts_metadata.json").is_file():
            previous.append(read_json(path)["title"])
    passages = {}
    for paragraph in evidence.values():
        for sentence in re.split(r"(?<=[.!?])\s+", paragraph["text"]):
            if 7 <= len(sentence.split()) <= 64:
                passages[str(len(passages) + 1)] = {"url": paragraph["url"], "text": sentence}
    if len(passages) < 3:
        raise ValueError("Research needs at least three usable source sentences.")
    schema = structure({"title": "string", "central_question": "string", "premise": "string",
                        "selection_reason": "string"},
                       {"facts": structure({"claim": "string", "source_id": "string"})})

    def validate(result):
        if len(result["facts"]) < 3 or len(result["facts"]) > 6:
            raise ValueError("Return three to six sourced facts.")
        if result["title"].casefold() in {title.casefold() for title in previous}:
            raise ValueError("Choose a different angle from prior production titles.")
        ids = [item["source_id"] for item in result["facts"]]
        if any(item not in passages for item in ids) or len(set(ids)) != len(ids):
            raise ValueError("Use distinct source sentence IDs from the supplied list.")

    selected, metrics = reason(
        "topic-researcher",
        "Pick one original short-form explanation grounded in the retrieved primary-source passages. "
        "Return 3 to 6 distinct facts. Cite the source sentence ID that supports each fact. "
        "Paraphrase claims and never introduce unsupported specifics.",
        {"requested_topic": topic, "prior_titles": previous, "passages": passages}, schema, validate)
    facts = selected.pop("facts")
    for fact in facts:
        passage = passages[fact["source_id"]]
        fact["source_url"] = passage["url"]
        fact["source_evidence"] = passage["text"]
    return artifact(job, "topic_research.json", "topic-researcher",
                    {**selected, "verified_facts": facts,
                     "source_urls": list(dict.fromkeys(fact["source_url"] for fact in facts)),
                     "reasoning": metrics, "duplicate_titles_checked": previous},
                    evidence=["Source sentences copied by ID from downloaded primary-source paragraphs."], issues=unavailable)


def script_and_review(job, topic, rate):
    review = None
    schema = structure({"title": "string", "narration": "string", "hook": "string"})
    review_schema = structure({
        "status": {"type": "string", "enum": ["approved", "revision_required"]},
        "notes": "string",
    }, {"issues": {"type": "string"}})

    for revision in range(1, 4):
        draft, writing = reason(
            "scriptwriter",
            "Write an English narration only, aiming for 130 to 150 spoken words or 55 to 60 seconds. "
            "Open with a concrete hook. Use only verified facts. Do not add precise details beyond those facts.",
            {"topic": topic, "prior_review": review}, schema)
        narration = draft["narration"].strip()
        count = len(re.findall(r"\b[\w'-]+\b", narration))
        review, reviewing = reason(
            "script-reviewer",
            "Independently verify every factual claim against the listed source evidence and claims. "
            "Reject unsupported additions. Check English, clarity and spoken format. Give actionable revision notes.",
            {"narration": narration, "word_count": count, "facts": topic["verified_facts"]}, review_schema)
        if not 105 <= count <= 180:
            review["status"] = "revision_required"
            review["issues"].append("Use 130 to 150 spoken words.")
        artifact(job, "script_review.json", "script-reviewer",
                 {**review, "revision": revision, "reasoning": reviewing}, ["topic_research.json"],
                 status=review["status"])
        if review["status"] == "approved" and not review["issues"]:
            (job / "narration.txt").write_text(narration + "\n", encoding="utf-8")
            artifact(job, "script_metadata.json", "scriptwriter",
                     {"title": draft["title"], "hook": draft["hook"], "language": "en",
                      "target_duration_seconds": [55, 60], "estimated_word_count": count,
                      "estimated_duration_seconds": round(count * 60 / rate, 2), "reasoning": writing},
                     ["topic_research.json", "script_review.json"])
            return narration
    raise ValueError("Script review did not approve the narration after three revisions.")


def auto_command():
    parser = ArgumentParser(description="Generate a researched English narration and animate it.")
    parser.add_argument("--topic", help="Optional topic focus")
    parser.add_argument("--source", action="append", help="Primary HTTPS source, repeatable")
    parser.add_argument("--no-open", action="store_true", help="Leave Blender closed")
    parser.add_argument("--narration-only", action="store_true", help="Stop after verified TTS audio")
    args = parser.parse_args()
    job = new_job("auto", {"topic": args.topic, "urls": args.source or SOURCES})
    print(f"JOB {job}", flush=True)
    timings = {}
    try:
        rate = 145
        now = perf_counter()
        topic = research(job, args.topic, args.source or SOURCES)
        timings["topic_research"] = perf_counter() - now
        now = perf_counter()
        narration = script_and_review(job, topic, rate)
        timings["script_and_review"] = perf_counter() - now
        now = perf_counter()
        provider = get_provider("tts")
        provider_name = provider.readiness()["provider"]
        audio = job / ("narration.mp3" if provider_name == "elevenlabs" else "narration.wav")
        for attempt in range(3):
            result = provider.synthesize(narration, audio, rate)
            if result.status != "ok":
                raise ValueError(result.reason)
            duration = measure_duration(audio)
            if duration is None:
                raise ValueError("Could not measure the TTS audio duration.")
            if 55 <= duration <= 60 or provider_name != "macos-say" or attempt == 2:
                break
            rate = round(rate * duration / 57.5)
        settings = dict(result.metadata)
        if provider_name == "macos-say" and not 55 <= duration <= 60:
            factor = duration / 57.5
            if 0.8 <= factor <= 1.25:
                generated = job / "tts_source.wav"
                audio.replace(generated)
                command = [os.environ.get("FFMPEG_EXECUTABLE") or "ffmpeg", "-nostdin", "-v", "error",
                           "-i", str(generated), "-af", f"atempo={factor:.8f}",
                           "-c:a", "pcm_s16le", str(audio)]
                completion = subprocess.run(command, capture_output=True, timeout=120)
                if completion.returncode:
                    raise ValueError("Could not fit generated narration to the production duration.")
                adjusted = measure_duration(audio)
                if adjusted is None:
                    raise ValueError("Could not measure the adjusted TTS audio.")
                settings.update(source_duration_seconds=duration, tempo_multiplier=factor,
                                tts_source=generated.name)
                duration = adjusted
        timings["tts"] = perf_counter() - now
        duration_ok = 55 <= duration <= 60
        artifact(job, "tts_metadata.json", "tts-generator",
                 {"provider": result.provider, "settings": settings, "language": "en",
                  "actual_duration_seconds": duration, "audio_format": audio.suffix[1:],
                  "target_duration_met": duration_ok, "generation_seconds": timings["tts"]},
                 ["narration.txt", "script_review.json"],
                 issues=[] if duration_ok else ["Provider audio falls outside the 55–60 second target."])
        print(f"NARRATION_READY {audio} {duration:.3f}s", flush=True)
        if not args.narration_only:
            run_job(job, audio, "en", 5, False, args.no_open, timings)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        artifact(job, "failure.json", "main-director", {"error": str(exc)}, status="failed")
        print(f"PRODUCTION_FAILED {exc}", file=sys.stderr)
        raise SystemExit(1) from None

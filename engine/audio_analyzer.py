"""Transcribe actual narration and measure speech features against decoded PCM."""
from array import array
from dataclasses import dataclass, field
import json
import math
import os
from pathlib import Path
import re
from statistics import mean
import subprocess
import sys
from tempfile import TemporaryDirectory
import wave

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
from providers.transcription import transcribe_pcm

FORMATS = {".wav", ".mp3", ".m4a"}
RATE = 16000


@dataclass
class TranscriptionResult:
    status: str
    error: str | None = None
    data: dict = field(default_factory=dict)

    def __getattr__(self, name):
        try:
            return self.data[name]
        except KeyError as exc:
            raise AttributeError(name) from exc

    def to_dict(self):
        return {"status": self.status, "error": self.error, **self.data}


def measure_duration(audio_path):
    result = subprocess.run(
        [os.environ.get("FFPROBE_EXECUTABLE") or "ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=duration:format=duration", "-of", "json", str(audio_path)],
        check=True, capture_output=True, text=True, timeout=30,
    )
    probe = json.loads(result.stdout)
    if not probe.get("streams"):
        raise ValueError("File does not contain an audio stream.")
    for data in (probe["streams"][0], probe.get("format", {})):
        try:
            duration = float(data["duration"])
        except (KeyError, ValueError):
            continue
        if math.isfinite(duration) and duration > 0:
            return duration
    return None


def decode(audio_path, output):
    result = subprocess.run(
        [os.environ.get("FFMPEG_EXECUTABLE") or "ffmpeg", "-nostdin", "-v", "error", "-xerror",
         "-i", str(audio_path), "-map", "0:a:0", "-ac", "1", "-ar", str(RATE),
         "-c:a", "pcm_s16le", str(output)],
        capture_output=True, text=True, timeout=3600,
    )
    if result.returncode:
        raise ValueError("Audio decoding failed: " + result.stderr.strip()[-400:])


def intensity(pcm_path):
    windows = []
    with wave.open(str(pcm_path)) as audio:
        if not audio.getnframes():
            raise ValueError("Audio contains no decoded samples.")
        duration = audio.getnframes() / RATE
        for start in range(0, audio.getnframes(), RATE // 20):
            values = array("h", audio.readframes(RATE // 20))
            if sys.byteorder != "little":
                values.byteswap()
            power = sum(sample * sample for sample in values) / len(values) / (32768 ** 2)
            windows.append((start / RATE, (start + len(values)) / RATE, power))
    peak = max(power for _, _, power in windows)
    silence_dbfs = max(-58, min(-35, 10 * math.log10(max(peak, 1e-12)) - 30))
    threshold = 10 ** (silence_dbfs / 10)
    silent = []
    start = None
    for a, _, power in windows + [(duration, duration, threshold)]:
        if power < threshold:
            if start is None:
                start = a
        elif start is not None:
            if a - start >= 0.199:
                silent.append({"start": start, "end": min(a, duration)})
            start = None
    return duration, windows, silent, round(silence_dbfs, 2)


def dbfs_between(windows, start, end):
    first = max(0, int(start * 20))
    last = math.ceil(end * 20)
    powers = [power for a, b, power in windows[first:last] if start < b and a < end]
    return round(10 * math.log10(max(mean(powers) if powers else 0, 1e-12)), 2)


def word_alignment(segment, duration):
    words = []
    current = None
    for token in segment.get("tokens", []):
        text = token["text"]
        if not text.strip() or re.fullmatch(r"\[_.*_\]", text.strip()):
            continue
        timing = token["offsets"]
        start, end = (min(duration, max(0, timing[key] / 1000)) for key in ("from", "to"))
        if current is None or text[0].isspace():
            current = {"text": text.strip(), "intervals": [], "scores": []}
            words.append(current)
        else:
            current["text"] += text
        if any(char.isalnum() for char in text):
            current["scores"].append(token["p"])
            if end > start:
                current["intervals"].append((start, end))
    return [
        {"text": w["text"], "start": w["intervals"][0][0] if w["intervals"] else None,
         "end": w["intervals"][-1][1] if w["intervals"] else None,
         "confidence": round(mean(w["scores"]), 5)}
        for w in words if w["scores"]
    ]


def split_sentences(segments, duration, windows):
    sentences, pending = [], []

    def emit(boundary):
        if not pending:
            return
        aligned = [word for word in pending if word["start"] is not None]
        if aligned:
            start, end = aligned[0]["start"], aligned[-1]["end"]
            evidence = "whisper.cpp lexical token offsets"
        else:
            start, end = boundary["start"], boundary["end"]
            evidence = "whisper.cpp phrase offsets"
        sentences.append({"id": len(sentences) + 1, "text": " ".join(w["text"] for w in pending),
                          "start": start, "end": end,
                          "rms_dbfs": dbfs_between(windows, start, end),
                          "timing_evidence": evidence})
        pending.clear()

    for segment in segments:
        for word in segment["words"]:
            pending.append(word)
            if re.search(r'[.!?]["\'”’)]*$', word["text"]) and not re.fullmatch(
                r"(?:[A-Z]|Mr|Mrs|Ms|Dr|St|vs|etc)\.", word["text"]
            ):
                emit(segment)
    if segments:
        emit(segments[-1])
    return sentences


def validate_analysis(data):
    duration = data["total_duration_seconds"]
    if not math.isfinite(duration) or duration <= 0 or not data["transcript"].strip():
        raise ValueError("Audio yielded no measurable speech.")
    for group in ("segments", "sentences", "silence_intervals", "natural_pauses"):
        if any(not 0 <= item["start"] < item["end"] <= duration + 1e-6 for item in data[group]):
            raise ValueError("Invalid audio interval in " + group)
    if not data["segments"] or not data["sentences"]:
        raise ValueError("Audio yielded no usable Whisper timings.")
    if any((word["start"] is None) != (word["end"] is None)
           or (word["start"] is not None and not 0 <= word["start"] < word["end"] <= duration)
           or not 0 <= word["confidence"] <= 1
           for word in data["words"]):
        raise ValueError("Invalid Whisper word data.")


def transcribe(audio_path, language=None, beam_size=5, vad_filter=True):
    audio_path = Path(audio_path).expanduser().resolve()
    try:
        if not audio_path.is_file() or audio_path.suffix.lower() not in FORMATS:
            raise ValueError("A readable WAV, MP3 or M4A narration file is required.")
        probe_duration = measure_duration(audio_path)
        with TemporaryDirectory(prefix="mixamo-audio-") as temp:
            pcm = Path(temp) / "analysis.wav"
            decode(audio_path, pcm)
            duration, windows, silence, silence_threshold = intensity(pcm)
            if max(power for _, _, power in windows) < 1e-7:
                raise ValueError("Decoded narration is silent.")
            raw, provider = transcribe_pcm(pcm, language or "auto", beam_size, vad_filter)
        segments = []
        for phrase in raw["transcription"]:
            start, end = (min(duration, max(0, phrase["offsets"][key] / 1000))
                          for key in ("from", "to"))
            words = word_alignment(phrase, duration)
            if not phrase["text"].strip() or end <= start or not words:
                continue
            segments.append({"start": start, "end": end, "text": phrase["text"].strip(),
                             "words": words, "confidence": round(mean(w["confidence"] for w in words), 5),
                             "rms_dbfs": dbfs_between(windows, start, end)})
        words = [word for segment in segments for word in segment["words"]]
        aligned = [word for word in words if word["start"] is not None]
        pauses = [{"start": a["end"], "end": b["start"], "source": "inter-word Whisper gap"}
                  for a, b in zip(aligned, aligned[1:]) if b["start"] - a["end"] >= 0.28]
        spoken_duration = sum(s["end"] - s["start"] for s in segments)
        data = {
            "audio_path": str(audio_path), "clock_source": "decoded_original_narration",
            "total_duration_seconds": duration, "duration": duration,
            "ffprobe_duration_seconds": probe_duration, "analysis_sample_rate": RATE,
            "language": raw["result"]["language"], **provider,
            "transcript": " ".join(segment["text"] for segment in segments),
            "segments": segments, "words": words,
            "sentences": split_sentences(segments, duration, windows),
            "natural_pauses": pauses, "silence_intervals": silence,
            "silence_threshold_dbfs": silence_threshold,
            "speech_pacing": round(len(words) / spoken_duration, 3) if spoken_duration else 0,
            "pacing_units": "words per second of aligned phrases",
            "overall_words_per_minute": round(60 * len(words) / duration, 2),
            "intensity_units": "RMS dBFS",
            "confidence": round(mean(w["confidence"] for w in words), 5) if words else None,
        }
        validate_analysis(data)
        return TranscriptionResult("ok", data=data)
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
        return TranscriptionResult("error", str(exc))


def analyze_job_audio(job_dir):
    directory = Path(job_dir)
    sources = [path for path in directory.iterdir() if path.stem == "narration" and path.suffix in FORMATS]
    if len(sources) != 1:
        return TranscriptionResult("error", "Expected exactly one narration file in the job.")
    return transcribe(sources[0])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: python3 engine/audio_analyzer.py <audio>")
    result = transcribe(sys.argv[1])
    print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    raise SystemExit(result.status != "ok")

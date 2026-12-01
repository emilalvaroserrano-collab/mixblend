"""Local and credential-configured production providers."""
import base64
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from urllib.error import HTTPError, URLError
from urllib.parse import quote
from urllib.request import Request, urlopen

from .base import BaseAdapter, ProviderResult, STATUS_ERROR, STATUS_OK, STATUS_UNAVAILABLE
from .transcription import executable, model_path


def post(url, payload, headers):
    request = Request(url, data=json.dumps(payload).encode(), headers={
        "Content-Type": "application/json", **headers,
    })
    try:
        with urlopen(request, timeout=180) as response:
            return response.read()
    except HTTPError as exc:
        raise ValueError(f"Provider returned HTTP {exc.code}.") from exc
    except URLError as exc:
        raise ValueError("Provider connection failed.") from exc


class TranscriptionAdapter(BaseAdapter):
    kind = "transcription"
    provider_env = "TRANSCRIPTION_PROVIDER"

    def readiness(self):
        return {"kind": self.kind, "provider": "whisper.cpp",
                "configured": bool(executable() and model_path()), "implementation": "local"}

    def transcribe(self, audio_path: str):
        from engine.audio_analyzer import transcribe

        result = transcribe(audio_path)
        return ProviderResult(result.status, "whisper.cpp", self.kind,
                              metadata=result.to_dict() if result.status == STATUS_OK else None,
                              reason=result.error)


class TTSAdapter(BaseAdapter):
    kind = "tts"
    provider_env = "TTS_PROVIDER"

    def readiness(self):
        provider = os.environ.get(self.provider_env) or "macos-say"
        if provider == "macos-say":
            missing = [] if shutil.which("say") else ["macOS say executable"]
        elif provider == "elevenlabs":
            missing = [name for name in ("TTS_API_KEY", "TTS_VOICE_ID")
                       if not os.environ.get(name) and not (name == "TTS_API_KEY" and os.environ.get("ELEVENLABS_API_KEY"))]
        else:
            missing = ["TTS_PROVIDER=macos-say|elevenlabs"]
        return {"kind": self.kind, "provider": provider, "configured": not missing, "missing": missing}

    def synthesize(self, text: str, output_path, rate=155):
        info = self.readiness()
        provider = info["provider"]
        if not info["configured"]:
            return ProviderResult(STATUS_UNAVAILABLE, provider, self.kind,
                                  reason="Missing: " + ", ".join(info["missing"]))
        output = Path(output_path)
        try:
            if provider == "macos-say":
                voice = os.environ.get("TTS_VOICE_ID") or "Samantha"
                with TemporaryDirectory(prefix="mixamo-tts-") as directory:
                    path = Path(directory) / "narration.txt"
                    path.write_text(text, encoding="utf-8")
                    command = ["say", "-v", voice, "-r", str(rate), "-f", str(path), "-o", str(output),
                               "--file-format=WAVE", "--data-format=LEI16@24000"]
                    result = subprocess.run(command, capture_output=True, text=True, timeout=120)
                    if result.returncode:
                        raise ValueError("macOS say failed: " + result.stderr.strip()[-200:])
                metadata = {"voice": voice, "model": "macOS system speech", "requested_wpm": rate}
            else:
                key = os.environ.get("TTS_API_KEY") or os.environ["ELEVENLABS_API_KEY"]
                voice = os.environ["TTS_VOICE_ID"]
                model = os.environ.get("TTS_MODEL") or "eleven_multilingual_v2"
                audio = post("https://api.elevenlabs.io/v1/text-to-speech/" + quote(voice, safe="")
                             + "?output_format=mp3_44100_128",
                             {"model_id": model, "text": text}, {"xi-api-key": key})
                output.write_bytes(audio)
                metadata = {"voice": voice, "model": model}
            return ProviderResult(STATUS_OK, provider, self.kind, str(output), metadata)
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return ProviderResult(STATUS_ERROR, provider, self.kind, reason=str(exc))


class ImageAdapter(BaseAdapter):
    kind = "image"
    provider_env = "IMAGE_PROVIDER"

    def readiness(self):
        provider = os.environ.get(self.provider_env) or "unset"
        key = os.environ.get("IMAGE_API_KEY") or os.environ.get("OPENAI_API_KEY")
        return {"kind": self.kind, "provider": provider, "configured": provider == "openai" and bool(key)}

    def generate_image(self, prompt: str, output_path):
        if not self.readiness()["configured"]:
            return ProviderResult(STATUS_UNAVAILABLE, "openai", self.kind,
                                  reason="Set IMAGE_PROVIDER=openai and IMAGE_API_KEY.")
        model = os.environ.get("IMAGE_MODEL") or "gpt-image-1"
        payload = {"model": model, "prompt": prompt, "size": "1024x1536", "output_format": "png", "n": 1}
        key = os.environ.get("IMAGE_API_KEY") or os.environ["OPENAI_API_KEY"]
        cache_key = sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()
        cache = Path.home() / ".cache/mixamo-studio/backgrounds" / (cache_key + ".png")
        try:
            cached = cache.is_file()
            if cached:
                data = cache.read_bytes()
            else:
                response = post("https://api.openai.com/v1/images/generations", payload,
                                {"Authorization": "Bearer " + key})
                data = base64.b64decode(json.loads(response)["data"][0]["b64_json"], validate=True)
                if not data.startswith(b"\x89PNG\r\n\x1a\n"):
                    raise ValueError("Image endpoint did not return a PNG.")
                cache.parent.mkdir(parents=True, exist_ok=True)
                with TemporaryDirectory(dir=cache.parent) as directory:
                    scratch = Path(directory) / cache.name
                    scratch.write_bytes(data)
                    scratch.replace(cache)
            output_path = Path(output_path)
            output_path.write_bytes(data)
            return ProviderResult(STATUS_OK, "openai", self.kind, str(output_path),
                                  {"model": model, "cache_hit": cached})
        except (OSError, KeyError, ValueError) as exc:
            return ProviderResult(STATUS_ERROR, "openai", self.kind, reason=str(exc))


class SoundAdapter(BaseAdapter):
    kind = "sound"
    provider_env = "SOUND_PROVIDER"
    credential_env = ("SOUND_API_KEY",)

    def generate_sound(self, prompt: str, output_path: str):
        return self.generate(prompt, output_path)

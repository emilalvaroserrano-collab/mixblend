"""Local whisper.cpp decoding with token timing and confidence."""
import json
import os
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory


def model_path():
    configured = os.environ.get("STUDIO_WHISPER_MODEL")
    candidates = [Path(configured).expanduser()] if configured else [
        Path.home() / ".cache/hyperframes/whisper/models/ggml-small.bin",
        Path.home() / ".cache/mixamo-studio/ggml-small.bin",
    ]
    return next((path for path in candidates if path.is_file()), None)


def executable():
    return shutil.which(os.environ.get("WHISPER_EXECUTABLE") or "whisper-cli")


def transcribe_pcm(audio, language="auto", beam_size=5, vad_filter=False):
    model, binary = model_path(), executable()
    if not model or not binary:
        raise ValueError("Install whisper-cli and set STUDIO_WHISPER_MODEL to a local ggml model.")
    command = [binary, "-m", str(model), "-f", str(audio), "-l", language,
               "-bs", str(beam_size), "-ml", "76", "-sow", "-ojf"]
    vad = os.environ.get("STUDIO_WHISPER_VAD_MODEL")
    if vad_filter and vad:
        command += ["--vad", "-vm", str(Path(vad).expanduser())]
    with TemporaryDirectory(prefix="mixamo-whisper-") as directory:
        out = Path(directory) / "transcript"
        run = subprocess.run(command + ["-of", str(out)], text=True,
                             capture_output=True, timeout=3600)
        if run.returncode or not out.with_suffix(".json").is_file():
            raise ValueError("whisper.cpp failed: " + run.stderr.strip()[-800:])
        with out.with_suffix(".json").open(encoding="utf-8") as stream:
            data = json.load(stream)
    return data, {"provider": "whisper.cpp", "model": model.name,
                  "metal_observed": "Metal" in run.stderr,
                  "vad_enabled": bool(vad_filter and vad),
                  "confidence_method": "mean decoder probability of lexical tokens"}

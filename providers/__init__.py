"""Provider adapters for the studio. Import-safe from project root."""
import json
import os
import sys

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)
from providers.adapters import (TranscriptionAdapter, TTSAdapter,  # noqa: E402
                                ImageAdapter, SoundAdapter)

CONFIG = json.load(open(os.path.join(_ROOT, "config", "studio.json"), encoding="utf-8"))


def get_provider(kind):
    return {
        "transcription": TranscriptionAdapter,
        "tts": TTSAdapter,
        "image": ImageAdapter,
        "sound": SoundAdapter,
    }[kind](CONFIG)


def status_report():
    return {
        "schema_version": "1.0",
        "policy": CONFIG["providers"]["policy"],
        "providers": {k: get_provider(k).readiness()
                      for k in ("transcription", "tts", "image", "sound")},
        "local_prototype_unblocked": True,
    }

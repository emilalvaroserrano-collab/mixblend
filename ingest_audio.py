"""Audio ingestion command for EXECUTION DIRECTIVE 004.

Reads narration audio from input/ directory, transcribes it with local whisper.cpp,
and produces a timestamped JSON analysis that Story Intelligence can consume.

Usage (from mixamo-studio root):
    python3 engine/audio_analyzer.py input/<audio_file>
    # or: python3 -c "from engine.audio_analyzer import analyze_job_audio; r = analyze_job_audio('jobs/job_004_audio_animation'); print(r.to_dict())"
"""
import json
import sys
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

def main():
    if len(sys.argv) < 2:
        print("Usage: python3 engine/audio_analyzer.py <audio_path> [--job-dir JOB_DIR]")
        sys.exit(1)

    audio_path = sys.argv[1]

    # If --job-dir given, look for audio in that job directory first
    job_dir = None
    if "--job-dir" in sys.argv:
        i = sys.argv.index("--job-dir")
        if i + 1 < len(sys.argv):
            job_dir = sys.argv[i + 1]

    from engine.audio_analyzer import analyze_job_audio, transcribe

    if job_dir and os.path.isdir(job_dir):
        result = analyze_job_audio(job_dir)
    else:
        result = transcribe(audio_path)

    if result.status == "error":
        print("TRANSCRIPTION_FAILED:", result.error, file=sys.stderr)
        sys.exit(1)

    # Output analysis JSON
    output_data = result.to_dict()
    output_data["audio_path"] = result.audio_path

    # Write alongside the audio or in the job dir
    if job_dir:
        out_path = os.path.join(job_dir, "audio_analysis.json")
    else:
        base = audio_path.rsplit(".", 1)[0]
        out_path = base + ".json"

    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(output_data, fh, indent=1, ensure_ascii=False)

    print("AUDIO_ANALYSIS_WRITTEN:", out_path)
    print("Duration: %s s | Language: %s | Segments: %d | Pacing: %.2f w/s"
          % (result.duration, result.language, len(result.segments),
             result.speech_pacing))

    # Print summary for downstream consumers
    print()
    print("=== TRANSCRIPT SUMMARY ===")
    print("Full transcript:", result.transcript)
    print()
    print("=== SEGMENTS (timestamped) ===")
    for seg in result.segments:
        print("[%s -> %s] %s" % (
            "%02d:%02d" % (seg["start"] // 60, seg["start"] % 60),
            "%02d:%02d" % (seg["end"] // 60, seg["end"] % 60),
            seg["text"]))

if __name__ == "__main__":
    main()

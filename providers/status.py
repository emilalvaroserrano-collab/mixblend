"""Print provider readiness (env var NAMES only, never values)."""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from providers import status_report  # noqa: E402

if __name__ == "__main__":
    print(json.dumps(status_report(), indent=1))

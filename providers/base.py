"""Provider adapter base: capability reporting only, no fabricated responses and no secret values."""
import os
from dataclasses import dataclass, asdict
from typing import Any, Dict, Optional

STATUS_OK = "ok"
STATUS_UNAVAILABLE = "unavailable"
STATUS_NOT_IMPLEMENTED = "not_implemented"
STATUS_ERROR = "error"


@dataclass
class ProviderResult:
    status: str
    provider: str
    operation: str
    output_path: Optional[str] = None
    metadata: Optional[Dict[str, Any]] = None
    reason: Optional[str] = None

    def to_dict(self):
        return asdict(self)


class BaseAdapter:
    """Local-first adapter. Subclasses implement real calls only when a provider is configured."""

    kind = "base"
    credential_env = ()
    provider_env = "PROVIDER"

    def __init__(self, config: dict):
        self.config = config
        self.provider_name = os.environ.get(self.provider_env, "") or "unset"

    def missing_env(self):
        return [name for name in self.credential_env if not os.environ.get(name)]

    def readiness(self):
        missing = self.missing_env()
        return {
            "kind": self.kind,
            "provider": self.provider_name,
            "configured": not missing,
            "missing_env_var_names": missing,
            "secret_values_exposed": False,
            "implementation": "local_stub_no_network_call",
        }

    def generate(self, *args, **kwargs):
        missing = self.missing_env()
        if missing:
            return ProviderResult(
                STATUS_UNAVAILABLE, self.provider_name, self.kind,
                reason="missing credential env var(s): " + ", ".join(missing))
        return ProviderResult(
            STATUS_NOT_IMPLEMENTED, self.provider_name, self.kind,
            reason="adapter interface prepared; no provider call implemented in local prototype")

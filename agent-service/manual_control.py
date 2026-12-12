"""Internal manual-control lease; not an authentication mechanism or public API.

Only a separate, verified human interface may construct and use this boundary.
The MCP user JWT is deliberately not sufficient to approve a manual session.
No login, screenshot stream, browser input, or cookie export endpoint is added.
"""
from dataclasses import dataclass
import time
from uuid import uuid4


@dataclass(frozen=True)
class ManualLease:
    lease_id: str
    account: str
    session_id: str
    expires_monotonic: float

    @classmethod
    def create(cls, account, session_id, ttl_seconds):
        if type(ttl_seconds) is not int or not 30 <= ttl_seconds <= 300:
            raise ValueError("Manual control must be between 30 and 300 seconds.")
        return cls(str(uuid4()), account, session_id, time.monotonic() + ttl_seconds)

    def expired(self):
        return time.monotonic() >= self.expires_monotonic

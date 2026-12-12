"""Short-lived one-use permits issued by trusted HUMAN-side server code only.

This registry is not proof that a user actually clicked a consent button.
A separately authenticated UI must provide that evidence before issuance.
No permit endpoint or model-facing tool exists in this sandbox delivery.
"""
from dataclasses import dataclass
from threading import Lock
import time
from uuid import uuid4

from profile_vault import _origin
from public_runtime import PRINCIPAL
from tenant_policy import TenantContext, _resource


@dataclass(frozen=True)
class _Permit:
    account: str
    action: str
    origin: str
    target_id: str
    expires: float


class ProfileConsentRegistry:
    def __init__(self):
        self._permits = {}
        self._lock = Lock()

    @staticmethod
    def _scope(ctx, action, origin, target_id):
        if PRINCIPAL.get() is not None or not isinstance(ctx, TenantContext):
            raise ValueError("Independent human consent required.")
        if action not in ("save", "restore"):
            raise ValueError("Invalid consent purpose.")
        return ctx.account, action, _origin(origin), _resource(target_id)

    def issue_after_human_confirmation(self, ctx, action, origin, target_id):
        """Server-only. Caller verifies human consent for exact action/target.

        Save target is a live manually controlled session ID; restore target
        is the approved profile ID. The future UI must prove those conditions.
        """
        account, action, origin, target_id = self._scope(ctx, action, origin, target_id)
        now = time.monotonic()
        with self._lock:
            self._permits = {k: p for k, p in self._permits.items() if p.expires > now}
            if len(self._permits) >= 32 or sum(p.account == account for p in self._permits.values()) >= 4:
                raise ValueError("Pending consent limit reached.")
            permit_id = str(uuid4())
            self._permits[permit_id] = _Permit(account, action, origin, target_id, now + 60)
            return permit_id

    def consume(self, ctx, action, origin, target_id, permit_id):
        scope = self._scope(ctx, action, origin, target_id)
        permit_id = _resource(permit_id)
        with self._lock:
            permit = self._permits.get(permit_id)
            if (permit is None or permit.expires <= time.monotonic()
                    or scope != (permit.account, permit.action, permit.origin, permit.target_id)):
                raise ValueError("Consent unavailable.")
            del self._permits[permit_id]

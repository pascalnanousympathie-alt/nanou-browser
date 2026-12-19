"""Separate, opt-in OAuth resource settings for the public sandbox.

The signed user-access claim must be issued by a trusted authorization-server
policy only for interactive user tokens, never machine-to-machine grants.
No owner token, API key, caller-supplied subject, or email-based identity.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from dataclasses import dataclass
from urllib.parse import urlsplit

from commercial_store import account_id
from oauth_resource import OAuthSettings, OAuthVerifier, _https_url
from tenant_policy import TenantContext


@dataclass(frozen=True)
class PublicOAuthSettings:
    issuer: str
    jwks_url: str
    resource: str
    client_id: str
    scope: str
    user_access_claim: str
    quota_admin_claim: str | None = None
    request_offline_access: bool = False

    def __post_init__(self):
        # Reuse the established fixed-resource, client and scope validation;
        # the placeholder is NOT an accepted owner or a public principal.
        OAuthSettings(self.issuer, self.jwks_url, self.resource,
                      "not-an-owner-public-settings", self.client_id, self.scope)
        if self.scope == "offline_access" or type(self.request_offline_access) is not bool:
            raise ValueError("Offline access cannot replace the public API permission.")
        if self.request_offline_access and len(self.resource) > 255:
            raise ValueError("The resource exceeds the grant marker limit.")
        _https_url(self.user_access_claim)
        resource = urlsplit(self.resource)
        claim = urlsplit(self.user_access_claim)
        if (claim.netloc != resource.netloc or not claim.path.startswith("/claims/")
                or claim.path == "/claims/"):
            raise ValueError("Use a dedicated, namespaced user-access claim.")
        if self.quota_admin_claim is not None:
            _https_url(self.quota_admin_claim)
            admin = urlsplit(self.quota_admin_claim)
            if (admin.netloc != resource.netloc or not admin.path.startswith("/claims/")
                    or admin.path == "/claims/" or self.quota_admin_claim == self.user_access_claim):
                raise ValueError("Use a separate namespaced verified Google email claim.")

    @property
    def metadata_url(self):
        p = urlsplit(self.resource)
        return f"{p.scheme}://{p.netloc}/.well-known/oauth-protected-resource/mcp"

    def requested_scopes(self):
        return [self.scope, "offline_access"] if self.request_offline_access else [self.scope]

    def metadata(self):
        return {"resource": self.resource, "authorization_servers": [self.issuer],
                "scopes_supported": self.requested_scopes(), "bearer_methods_supported": ["header"]}

    def challenge(self):
        scopes = " ".join(self.requested_scopes())
        return f'Bearer resource_metadata="{self.metadata_url}", scope="{scopes}"'

    def require_separate_from_owner(self, owner: OAuthSettings | None):
        if owner is not None and (self.issuer == owner.issuer or
                                  self.resource == owner.resource or
                                  self.client_id == owner.client_id):
            raise ValueError("Public sandbox must use a separate issuer, resource and client.")


class PublicOAuthVerifier(OAuthVerifier):
    def __init__(self, settings: PublicOAuthSettings, *, quota_ledger=None):
        if not isinstance(settings, PublicOAuthSettings):
            raise TypeError("Separate public OAuth settings required.")
        if bool(settings.quota_admin_claim) != (quota_ledger is not None):
            raise ValueError("Verified admin claim and private ledger must be configured together.")
        super().__init__(settings)
        self._quota_ledger = quota_ledger

    async def verify(self, token: str) -> bool:
        # Do not accidentally substitute this verifier into the old BearerGuard.
        return False

    async def authenticate(self, token: str) -> TenantContext | None:
        claims = await self._verified_claims(token)
        if claims is None:
            return None
        if claims.get(self.settings.user_access_claim) is not True:
            return None
        if claims.get("gty") == "client-credentials" or claims["sub"].endswith("@clients"):
            return None
        try:
            ctx = TenantContext(account_id(self.settings.issuer, claims["sub"]))
        except ValueError:
            return None
        if self._quota_ledger is not None:
            # The IdP policy must emit this claim solely from its verified
            # Google identity fields, never request/user-editable metadata.
            admin = claims.get(self.settings.quota_admin_claim)
            email = None
            if (claims["sub"].startswith("google-oauth2|") and isinstance(admin, dict)
                    and set(admin) == {"email", "email_verified", "connection"}
                    and admin["email_verified"] is True and admin["connection"] == "google-oauth2"):
                email = admin["email"]
            try:
                await asyncio.to_thread(self._quota_ledger.sync_quota_admin,
                                        ctx.account, email, claims["exp"], datetime.now(timezone.utc))
            except Exception:
                # Never allow an unverifiable admin lease to leak into a call.
                return None
        return ctx

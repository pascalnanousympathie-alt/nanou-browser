"""Separate, opt-in OAuth resource settings for the public sandbox.

The signed user-access claim must be issued by a trusted authorization-server
policy only for interactive user tokens, never machine-to-machine grants.
No owner token, API key, caller-supplied subject, or email-based identity.
"""
from __future__ import annotations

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

    def __post_init__(self):
        # Reuse the established fixed-resource, client and scope validation;
        # the placeholder is NOT an accepted owner or a public principal.
        OAuthSettings(self.issuer, self.jwks_url, self.resource,
                      "not-an-owner-public-settings", self.client_id, self.scope)
        _https_url(self.user_access_claim)
        resource = urlsplit(self.resource)
        claim = urlsplit(self.user_access_claim)
        if (claim.netloc != resource.netloc or not claim.path.startswith("/claims/")
                or claim.path == "/claims/"):
            raise ValueError("Use a dedicated, namespaced user-access claim.")

    @property
    def metadata_url(self):
        p = urlsplit(self.resource)
        return f"{p.scheme}://{p.netloc}/.well-known/oauth-protected-resource/mcp"

    def metadata(self):
        return {"resource": self.resource, "authorization_servers": [self.issuer],
                "scopes_supported": [self.scope], "bearer_methods_supported": ["header"]}

    def challenge(self):
        return f'Bearer resource_metadata="{self.metadata_url}", scope="{self.scope}"'

    def require_separate_from_owner(self, owner: OAuthSettings | None):
        if owner is not None and (self.issuer == owner.issuer or
                                  self.resource == owner.resource or
                                  self.client_id == owner.client_id):
            raise ValueError("Public sandbox must use a separate issuer, resource and client.")


class PublicOAuthVerifier(OAuthVerifier):
    def __init__(self, settings: PublicOAuthSettings):
        if not isinstance(settings, PublicOAuthSettings):
            raise TypeError("Separate public OAuth settings required.")
        super().__init__(settings)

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
            return TenantContext(account_id(self.settings.issuer, claims["sub"]))
        except ValueError:
            return None

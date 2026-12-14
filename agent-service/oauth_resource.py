"""Owner-scoped OAuth resource-server support for the Nanou MCP preview.

Token issuance and consent belong to an independently trusted OAuth server.
Never accept an issuer, JWKS URL, subject, or resource from a tool/request.
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import re
import time
from dataclasses import dataclass
from functools import lru_cache
from urllib.parse import urlsplit

import httpx
import jwt

ALGORITHMS = ("RS256", "ES256")
JWKS_TTL = 300
MAX_JWKS_BYTES = 131072
CONFIG_KEYS = (
    "NANOU_OAUTH_ISSUER",
    "NANOU_OAUTH_JWKS_URL",
    "NANOU_OAUTH_RESOURCE",
    "NANOU_OAUTH_OWNER_SUB",
    "NANOU_OAUTH_CLIENT_ID",
    "NANOU_OAUTH_SCOPE",
)


def _https_url(value: str) -> str:
    parts = urlsplit(value)
    if (
        parts.scheme != "https" or not parts.hostname or parts.username
        or parts.password or parts.query or parts.fragment or parts.port not in (None, 443)
        or not value.isascii() or any(c.isspace() for c in value)
        or parts.hostname == "localhost" or parts.hostname.endswith((".localhost", ".local"))
    ):
        raise ValueError("OAuth URLs must be fixed public HTTPS URLs.")
    try:
        ip = ipaddress.ip_address(parts.hostname)
    except ValueError:
        if "." not in parts.hostname:
            raise ValueError("OAuth hostname must be fully qualified.")
    else:
        if not ip.is_global:
            raise ValueError("OAuth URL must not use a private IP address.")
    return value


@dataclass(frozen=True)
class OAuthSettings:
    issuer: str
    jwks_url: str
    resource: str
    owner_sub: str
    client_id: str
    scope: str
    request_offline_access: bool = False

    def __post_init__(self):
        for value in (self.issuer, self.jwks_url, self.resource):
            _https_url(value)
        issuer, jwks, resource = map(urlsplit, (self.issuer, self.jwks_url, self.resource))
        if issuer.netloc != jwks.netloc:
            raise ValueError("JWKS must use the configured issuer's origin.")
        if resource.path != "/mcp":
            raise ValueError("OAuth resource must be the exact HTTPS /mcp endpoint.")
        for value in (self.owner_sub, self.client_id):
            if not value or len(value) > 1024 or any(c.isspace() or ord(c) < 32 for c in value):
                raise ValueError("A fixed owner subject and client ID are required.")
        if not re.fullmatch(r"[A-Za-z0-9:_-]{1,80}", self.scope):
            raise ValueError("A single explicit OAuth scope is required.")
        if type(self.request_offline_access) is not bool or self.scope == "offline_access":
            raise ValueError("Invalid refresh negotiation configuration.")

    @property
    def metadata_url(self) -> str:
        p = urlsplit(self.resource)
        return f"{p.scheme}://{p.netloc}/.well-known/oauth-protected-resource/mcp"

    @property
    def requested_scopes(self) -> list[str]:
        # Offline access requests renewal, never API authorization.
        return [self.scope, "offline_access"] if self.request_offline_access else [self.scope]

    def metadata(self) -> dict:
        return {
            "resource": self.resource,
            "authorization_servers": [self.issuer],
            "scopes_supported": self.requested_scopes,
            "bearer_methods_supported": ["header"],
        }

    def challenge(self) -> str:
        scopes = " ".join(self.requested_scopes)
        return f'Bearer resource_metadata="{self.metadata_url}", scope="{scopes}"'


class OAuthVerifier:
    """Cache only public signing keys; access tokens and claims are never stored."""

    def __init__(self, settings: OAuthSettings):
        self.settings = settings
        self._keys: dict[str, dict] = {}
        self._next_fetch = 0.0
        self._lock = asyncio.Lock()

    async def _fetch_jwks(self) -> dict:
        # No redirects or proxy environment variables: the URL is owner-configured.
        async with httpx.AsyncClient(timeout=5.0, follow_redirects=False, trust_env=False) as client:
            async with client.stream("GET", self.settings.jwks_url, headers={"Accept": "application/json"}) as response:
                response.raise_for_status()
                chunks = bytearray()
                async for data in response.aiter_bytes():
                    chunks.extend(data)
                    if len(chunks) > MAX_JWKS_BYTES:
                        raise ValueError("Signing key response too large.")
        payload = json.loads(chunks)
        if not isinstance(payload, dict):
            raise ValueError("Invalid JWKS.")
        return payload

    async def _key_for(self, kid: str) -> dict | None:
        async with self._lock:
            if time.monotonic() >= self._next_fetch:
                # Cache failures briefly as well, preventing a bogus-kid fetch storm.
                self._keys = {}
                self._next_fetch = time.monotonic() + JWKS_TTL
                try:
                    data = await self._fetch_jwks()
                    keys = data.get("keys")
                    if not isinstance(keys, list) or not 1 <= len(keys) <= 32:
                        return None
                    new_keys = {}
                    for key in keys:
                        if not isinstance(key, dict):
                            return None
                        key_id = key.get("kid")
                        if not isinstance(key_id, str) or not 1 <= len(key_id) <= 128 or key_id in new_keys:
                            return None
                        new_keys[key_id] = key
                    self._keys = new_keys
                except (httpx.HTTPError, ValueError, TypeError):
                    self._next_fetch = time.monotonic() + 30
                    return None
            return self._keys.get(kid)

    async def verify(self, token: str) -> bool:
        if not isinstance(token, str) or not 1 <= len(token) <= 16384 or token.count(".") != 2:
            return False
        try:
            header = jwt.get_unverified_header(token)
            alg, kid = header.get("alg"), header.get("kid")
            if alg not in ALGORITHMS or not isinstance(kid, str) or not 1 <= len(kid) <= 128:
                return False
            if any(x in header for x in ("jku", "jwk", "x5u", "crit")):
                return False
            key = await self._key_for(kid)
            if (
                not key or key.get("use", "sig") != "sig"
                or key.get("alg", alg) != alg
                or key.get("kty") != ("RSA" if alg == "RS256" else "EC")
                or ("key_ops" in key and "verify" not in key["key_ops"])
            ):
                return False
            signing_key = jwt.PyJWK.from_dict(key, algorithm=alg).key
            claims = jwt.decode(
                token, signing_key, algorithms=[alg], issuer=self.settings.issuer,
                audience=self.settings.resource,
                options={"require": ["iss", "sub", "aud", "iat", "exp", "scope"]},
                leeway=5,
            )
            if claims["sub"] != self.settings.owner_sub:
                return False
            # Do not authorize multi-resource tokens or ambiguous client identity.
            if claims["aud"] not in (self.settings.resource, [self.settings.resource]):
                return False
            client_claims = [claims[k] for k in ("client_id", "azp") if k in claims]
            if not client_claims or any(c != self.settings.client_id for c in client_claims):
                return False
            scope = claims["scope"]
            if not isinstance(scope, str) or self.settings.scope not in scope.split():
                return False
            if (
                type(claims["iat"]) is not int or type(claims["exp"]) is not int
                or not 0 < claims["exp"] - claims["iat"] <= 3600
            ):
                return False
            return True
        except (jwt.PyJWTError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            return False


@lru_cache(maxsize=4)
def _verifier(values: tuple[str, ...], request_offline_access: bool = False) -> OAuthVerifier | None:
    if not all(values):
        return None
    try:
        return OAuthVerifier(OAuthSettings(*values, request_offline_access=request_offline_access))
    except ValueError:
        # Keep the legacy Bearer guard intact; never publish invalid metadata.
        return None


def configured_oauth() -> OAuthVerifier | None:
    return _verifier(tuple(os.environ.get(key, "").strip() for key in CONFIG_KEYS),
                     os.environ.get("NANOU_OAUTH_REQUEST_OFFLINE_ACCESS") == "true")

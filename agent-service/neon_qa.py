"""Small, invite-only MCP pilot on a distinct Neon project. No owner or merchant routes."""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from tempfile import TemporaryDirectory

import jwt
from commercial_store import SandboxLedger, account_id
from preprod_probe import _FixedPage, SITE
from public_entrypoint import OWNER_ONLY_ENV, BILLING_ENV_PREFIXES
from public_mcp import create_public_mcp_app
from public_oauth import PublicOAuthSettings, PublicOAuthVerifier
from starlette.responses import FileResponse, JSONResponse
from tenant_policy import SandboxTenantGate, TenantContext

UI = Path(__file__).with_name("neon_qa_ui")
CHATGPT = "https://chatgpt.com/oauth/client.json"
SCOPES = frozenset({"openid", "email", "offline_access"})


@dataclass(frozen=True)
class Pilot:
    issuer: str
    origin: str
    client: str
    accounts: frozenset[str] = field(repr=False)

    def __post_init__(self):
        if not re.fullmatch(r"https://ep-[a-z0-9-]+\.neonauth\.(?:[a-z0-9-]+\.)+neon\.tech/nanou_qa_auth/auth", self.issuer):
            raise ValueError("Dedicated Neon QA issuer required.")
        if not re.fullmatch(r"https://nanou-browser-oauth-qa(?:-[a-z0-9]+)?\.onrender\.com", self.origin):
            raise ValueError("Dedicated Render QA service required.")
        if self.client != CHATGPT and not re.fullmatch(
                r"https://chatgpt\.com/oauth/[a-zA-Z0-9_-]{1,160}/client\.json", self.client):
            raise ValueError("Pin one ChatGPT client metadata document.")
        if (not isinstance(self.accounts, frozenset) or len(self.accounts) > 2
                or any(not re.fullmatch("[a-f0-9]{64}", x) for x in self.accounts)):
            raise ValueError("Invalid QA account list.")

    def oauth(self):
        # Standard metadata only. The Neon policy below uses a signed, pinned
        # issuer/subject pair. The normal Auth0 verifier remains independent.
        return PublicOAuthSettings(
            self.issuer, self.issuer + "/.well-known/jwks.json", self.origin + "/mcp",
            self.client, "openid", self.origin + "/claims/user_access", request_offline_access=True,
        )


class NeonPilotVerifier(PublicOAuthVerifier):
    def __init__(self, pilot: Pilot):
        super().__init__(pilot.oauth())
        self.pilot = pilot

    async def authenticate(self, token):
        # No owner fallback. Use the bounded HTTPS key cache and a single Ed25519
        # policy for this provider only. No symmetric or caller-provided keys.
        if not self.pilot.accounts or not isinstance(token, str) or not 1 <= len(token) <= 16384 or token.count(".") != 2:
            return None
        try:
            header = jwt.get_unverified_header(token)
            kid = header.get("kid")
            if (header.get("alg") != "EdDSA" or not isinstance(kid, str) or not 1 <= len(kid) <= 128
                    or any(k in header for k in ("crit", "jku", "jwk", "x5u", "x5c"))):
                return None
            key = await self._key_for(kid)
            if (not key or key.get("kty") != "OKP" or key.get("crv") != "Ed25519"
                    or key.get("alg", "EdDSA") != "EdDSA" or key.get("use", "sig") != "sig"
                    or "d" in key or key.get("key_ops", ["verify"]) != ["verify"]):
                return None
            cfg = self.settings
            claims = jwt.decode(
                token, jwt.PyJWK.from_dict(key, algorithm="EdDSA").key, algorithms=["EdDSA"],
                audience=cfg.resource, issuer=cfg.issuer, leeway=5,
                options={"require": ["iss", "aud", "sub", "client_id", "scope", "iat", "exp"]},
            )
            if (claims["client_id"] != cfg.client_id or claims.get("azp", cfg.client_id) != cfg.client_id
                    or type(claims["iat"]) is not int or type(claims["exp"]) is not int
                    or not 0 < claims["exp"] - claims["iat"] <= 3600
                    or not isinstance(claims["scope"], str)
                    or not {"openid"} <= set(claims["scope"].split()) <= SCOPES):
                return None
            # OIDC can add exactly this issuer's UserInfo endpoint.
            aud = claims["aud"]
            if aud != cfg.resource and aud != [cfg.resource] and not (
                    isinstance(aud, list) and len(aud) == 2
                    and set(aud) == {cfg.resource, cfg.issuer + "/oauth2/userinfo"}):
                return None
            identity = account_id(cfg.issuer, claims["sub"])
            return TenantContext(identity) if identity in self.pilot.accounts else None
        except (jwt.PyJWTError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            return None


class DemoPage(_FixedPage):
    """Only a local fixture. No third-party Chromium navigation or data entry."""
    async def _approved_url(self, url):
        if url != SITE:
            raise ValueError("Only https://example.org/ is available in this pilot.")
        return await super()._approved_url(url)


class PilotApp:
    def __init__(self, pilot, mcp, directory):
        self.pilot, self.mcp, self.directory = pilot, mcp, directory

    async def __call__(self, scope, receive, send):
        if scope["type"] == "lifespan":
            try:
                await self.mcp(scope, receive, send)
            finally:
                self.directory.cleanup()
            return
        path = scope.get("path")
        if scope["type"] != "http" or scope["method"] not in {"GET", "HEAD"} or path not in {
                "/", "/auth/login", "/auth/consent", "/qa-login.js", "/auth/config"}:
            return await self.mcp(scope, receive, send)
        headers = {
            "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
            "X-Content-Type-Options": "nosniff", "X-Frame-Options": "DENY",
            "Content-Security-Policy": (
                "default-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'none'; "
                "style-src 'unsafe-inline'; script-src 'self'; connect-src 'self' " + self.pilot.issuer + "/"
            ),
        }
        if not self.pilot.accounts and path != "/auth/config":
            response = JSONResponse({"status": "QA sign-in is disabled."}, status_code=403, headers=headers)
        elif path == "/auth/config":
            response = JSONResponse({"issuer": self.pilot.issuer, "client": self.pilot.client,
                                     "resource": self.pilot.origin + "/mcp"}, headers=headers)
        else:
            response = FileResponse(UI / ("qa-login.js" if path == "/qa-login.js" else "login.html"),
                                    headers=headers)
        await response(scope, receive, send)


def create_app():
    env = os.environ
    if (os.name != "posix" or os.geteuid() == 0 or env.get("NANOU_NEON_QA_ONLY") != "true"
            or any(env.get(k) for k in OWNER_ONLY_ENV)
            or any(k.startswith(BILLING_ENV_PREFIXES + ("NANOU_PUBLIC_", "NANOU_PRIVATE_", "NANOU_CREDENTIAL_"))
                   and v for k, v in env.items())
            or env.get("DATABASE_URL")):
        raise RuntimeError("Clean, separate non-root QA worker required.")
    # Provision discovery before any invitation is transferred. An unconfigured
    # service cannot sign anyone in or retrieve a signing key on their behalf.
    pins = env.get("NANOU_QA_ACCOUNTS", "")
    pilot = Pilot(env["NANOU_QA_ISSUER"], env["RENDER_EXTERNAL_URL"], env.get("NANOU_QA_CLIENT", CHATGPT),
                  frozenset(pins.split(",")) if pins else frozenset())
    directory = TemporaryDirectory(prefix="nanou-qa-")
    ledger = SandboxLedger(Path(directory.name) / "pilot.sqlite", pro_price_mga=25000)
    mcp, _, _ = create_public_mcp_app(NeonPilotVerifier(pilot), SandboxTenantGate(ledger),
                                      DemoPage, max_accounts=2, idle_seconds=300)
    return PilotApp(pilot, mcp, directory)

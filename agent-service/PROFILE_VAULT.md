# Local encrypted profile vault — foundation only

This module is not registered as an MCP tool, not wired into Playwright, and
not copied into the hosted browser Docker image. No actual browser cookies,
credentials or existing user data are accessed by this change.

The owner-local SQLite vault stores browser state only as AES-256-GCM
ciphertext with a random nonce and authenticated metadata (owner, profile,
exact HTTPS origin, expiry and key ID). A private POSIX directory and
private regular database file are mandatory. Tests use random ephemeral
keys and synthetic state. It supports encrypted save, reopening the same
local store, metadata listing and revocation with owner isolation. The
initial policy rejects cross-origin state, parent-domain cookies, insecure
cookies, unsupported IndexedDB/partitioned storage, excessive state and
expired profiles. This intentionally excludes some complex SSO flows.

The module expects an independently verified owner approval before either
save_approved or load_approved is called. These internal Python functions
must never be exposed as MCP tools or return cookies to the model. Before
integration: implement a separate human-controlled login/consent interface,
one-time approval tied to session/profile/owner, restricted browser contexts
with exact origin and safe navigation, key rotation, audit/redaction,
encrypted durable cloud storage and tests against an isolated account.
Render Free's ephemeral filesystem cannot provide restart-safe cloud
storage; do not put real profiles in it. Keep keys in an owner-approved
secret manager, not SQLite, git, chat or logs. No key, database or live
profile has been provisioned.

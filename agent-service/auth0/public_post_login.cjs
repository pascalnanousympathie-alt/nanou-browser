// Deploy only in the separately provisioned public sandbox Auth0 tenant.
// No email allowlist, OAuth secret, token, or production configuration here.
exports.onExecutePostLogin = async (event, api) => {
  const config = event.secrets ?? {};
  const tenant = config.NANOU_PUBLIC_TENANT_ID;
  const client = config.NANOU_PUBLIC_CLIENT_ID;
  const resource = config.NANOU_PUBLIC_RESOURCE;
  const google = config.NANOU_PUBLIC_GOOGLE_CONNECTION_ID;
  if (![tenant, client, resource, google].every(v => typeof v === "string" && v.length > 0)) return;
  let url;
  try { url = new URL(resource); } catch { return; }
  if (url.protocol !== "https:" || url.pathname !== "/mcp" || url.username ||
      url.password || url.search || url.hash || url.port || resource !== url.origin + "/mcp") return;
  if (event.tenant?.id !== tenant || event.client?.client_id !== client ||
      event.resource_server?.identifier !== resource) return;
  const user = event.user;
  if (typeof user?.user_id !== "string" || !user.user_id || user.user_id.endsWith("@clients")) return;
  const tx = event.transaction;
  const codeGrant = tx?.protocol === "oidc-basic-profile" &&
    Array.isArray(tx.response_type) && tx.response_type.length === 1 && tx.response_type[0] === "code";
  const renewal = config.NANOU_PUBLIC_OAUTH_REQUEST_OFFLINE_ACCESS === "true";
  // Only the Action can set this non-sensitive grant marker. Never copy claims
  // from request parameters or user metadata. Recheck current identity each time.
  const marker = "nanou_public_code_v1";
  const refresh = renewal && tx?.protocol === "oauth2-refresh-token" &&
    event.refresh_token?.metadata?.[marker] === resource;
  if (!codeGrant && !refresh) return;
  if (renewal && resource.length <= 255 && typeof api.refreshToken?.setMetadata === "function") {
    api.refreshToken.setMetadata(marker, resource);
  }
  api.accessToken.setCustomClaim(url.origin + "/claims/user_access", true);
  // Only the primary, unlinked Google identity from the exact configured
  // social connection may supply an email claim. Never use metadata,
  // request fields, an ID-token supplied by the caller, or linked identities.
  const ids = user.identities;
  if (event.connection?.id !== google || event.connection?.strategy !== "google-oauth2" ||
      !user.user_id.startsWith("google-oauth2|") || !Array.isArray(ids) || ids.length !== 1 ||
      ids[0]?.provider !== "google-oauth2" || ids[0]?.isSocial !== true ||
      typeof ids[0]?.user_id !== "string" || user.user_id !== "google-oauth2|" + ids[0].user_id ||
      ids[0].connection !== event.connection.name || user.email_verified !== true ||
      typeof user.email !== "string" || user.email.length > 254 ||
      !/^[A-Za-z0-9][A-Za-z0-9._+-]{0,63}@[A-Za-z0-9][A-Za-z0-9.-]{0,188}[A-Za-z0-9]$/.test(user.email)) return;
  api.accessToken.setCustomClaim(url.origin + "/claims/verified_google_email",
    {email: user.email.toLowerCase(), email_verified: true, connection: "google-oauth2"});
};

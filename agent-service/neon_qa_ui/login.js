import { createAuthClient } from "@neon/auth";

const el = id => document.getElementById(id);
function fail() {
  for (const button of document.querySelectorAll("button")) button.hidden = true;
  el("message").textContent = "Tsy azo tohizana ity fangatahana ity. Avereno avy ao amin’ny Nanou Browser QA ao ChatGPT ny fidirana.";
}
function bind(id, action) {
  const button = el(id);
  button.hidden = false;
  button.onclick = async () => {
    for (const item of document.querySelectorAll("button")) item.disabled = true;
    try {
      const result = await action();
      if (!result || result.error) fail();
    } catch { fail(); }
  };
}
async function start() {
  if (location.pathname === "/") return;
  const query = new URLSearchParams(location.search);
  const one = key => query.getAll(key).length === 1 ? query.get(key) : null;
  if (!one("sig")) return fail();
  const cfg = await (await fetch("/auth/config", { cache: "no-store" })).json();
  const scopes = (one("scope") || "").split(/\s+/).filter(Boolean);
  const redirect = new URL(one("redirect_uri"));
  const path = new URL(cfg.client).pathname;
  const callback = path === "/oauth/client.json"
    ? "https://chatgpt.com/connector_platform_oauth_redirect"
    : "https://chatgpt.com/connector/oauth/" + path.split("/")[2];
  if (redirect.href !== callback || one("client_id") !== cfg.client || one("resource") !== cfg.resource ||
      cfg.resource !== location.origin + "/mcp" || redirect.origin !== "https://chatgpt.com" ||
      redirect.username || redirect.password || !scopes.includes("openid") ||
      scopes.some(x => !["openid", "email", "offline_access"].includes(x))) return fail();

  const auth = createAuthClient(cfg.issuer);
  const { data } = await auth.getSession();
  if (location.pathname === "/auth/login") {
    if (data?.user) {
      el("message").textContent = "Manamarina ny fidiranao…";
      const result = await auth.oauth2.continue({ selected: true });
      if (result.error) fail();
      return;
    }
    el("message").textContent = "Safidio ny kaonty Google nahazo alalana hampiasa ny Nanou Browser QA.";
    bind("google", () => auth.signIn.social({ provider: "google", callbackURL: location.href }));
    return;
  }
  if (!data?.user || location.pathname !== "/auth/consent") return fail();
  const { data: client, error } = await auth.oauth2.publicClient({query: {client_id: cfg.client}});
  if (error || !client || client.client_id !== cfg.client) return fail();
  // Some provider versions return the public name and ID only. In that case
  // show the exact redirect from the pinned, signed authorization request.
  const destinations = client.redirect_uris ?? [callback];
  if (!Array.isArray(destinations) || !destinations.includes(callback)) return fail();
  const hosts = [...new Set(destinations.map(uri => new URL(uri).host))];
  if (hosts.some(host => host !== "chatgpt.com")) return fail();
  el("heading").textContent = "Homena alalana ve i ChatGPT?";
  el("message").textContent = "Afaka mampiasa ny navigateur andrana amin’ny anaranao i ChatGPT." +
    (scopes.includes("email") ? " Afaka mahazo ny adiresy mailakao i ChatGPT hanamarinana ny kaontinao." : "") +
    (scopes.includes("offline_access") ? " Afaka manavao ny fidirana na tsy eo aza ianao." : "");
  el("client").textContent = client.client_name || cfg.client;
  el("hosts").textContent = hosts.join(", ");
  el("resource").textContent = cfg.resource;
  el("scopes").textContent = scopes.join(", ");
  el("details").hidden = false;
  bind("allow", () => auth.oauth2.consent({ accept: true }));
  bind("deny", () => auth.oauth2.consent({ accept: false }));
}
start().catch(fail);

import { createAuthClient } from "@neon/auth";

const el = id => document.getElementById(id);
function fail(message) {
  for (const section of document.querySelectorAll("section, button, dl")) section.hidden = true;
  el("otp").value = "";
  el("email").value = "";
  el("message").textContent = typeof message === "string" ? message : "Tsy azo tohizana ity fangatahana ity. Avereno avy ao amin’ny Nanou Browser QA ao ChatGPT ny fidirana.";
}
function bind(id, action) {
  const button = el(id);
  button.hidden = false;
  button.onclick = async () => {
    for (const item of document.querySelectorAll("button")) item.disabled = true;
    try {
      const result = await action();
      if (!result || result.error) fail("Tsy voamarina ny valin’i Neon. Hamarino aloha ny connexion ao amin’ny ChatGPT.");
    } catch { fail("Tapaka ny fifandraisana. Hamarino aloha ny connexion ao amin’ny ChatGPT."); }
  };
}
// When a different tab changes accounts, the last session in the SDK cache
// may no longer represent the browser. Never use that cache for a switch.
async function currentSession(auth) {
  const result = await auth.getSession({fetchOptions: {headers: {"X-Force-Fetch": "1"}}});
  if (result.error) throw new Error("Session unavailable");
  return result.data;
}
function emailLogin(auth, switching = false) {
  const message = el("message");
  message.textContent = "Ampiasao ny mailaka nahazo alalana. Handefa kaody indray mandeha i Neon.";
  el("emailStep").hidden = false;
  const send = el("sendCode"), verify = el("verify");
  const email = el("email"), otp = el("otp");
  const resend = el("resend");
  let allowedAt = 0;
  const updateResend = () => {
    const seconds = Math.ceil((allowedAt - Date.now()) / 1000);
    resend.disabled = seconds > 0 || verify.disabled;
    resend.textContent = seconds > 0 ? "Kaody vaovao afaka " + seconds + " s" : "Hangataka kaody vaovao";
    if (seconds > 0) setTimeout(updateResend, 1000);
  };
  resend.onclick = () => {
    if (resend.disabled || verify.disabled || Date.now() < allowedAt) return;
    otp.value = "";
    el("codeStep").hidden = true;
    email.readOnly = false;
    send.disabled = false;
    el("emailStep").hidden = false;
    message.textContent = "Hamarino ny adiresy mailaka ary tsindrio ny bokotra handraisana kaody vaovao.";
    email.focus();
  };
  send.onclick = async () => {
    if (send.disabled || !email.reportValidity()) return;
    send.disabled = true;
    const address = email.value.trim();
    email.readOnly = true;
    try {
      if (switching) {
        const current = await currentSession(auth);
        if (current?.user?.email?.toLowerCase() === address.toLowerCase()) {
          message.textContent = "Efa misokatra io kaonty io. Mampiasà mailaka QA hafa.";
          email.value = "";
          email.readOnly = false;
          send.disabled = false;
          return;
        }
      }
      const sent = await auth.emailOtp.sendVerificationOtp({ email: address, type: "sign-in" });
      if (sent.error) return fail("Tsy afaka nandefa kaody i Neon. Avereno avy ao amin’ny ChatGPT rehefa afaka kelikely.");
    } catch { return fail(); }
    allowedAt = Date.now() + 30000;
    updateResend();
    el("emailStep").hidden = true;
    el("codeStep").hidden = false;
    message.textContent = "Jereo ny mailakao. Ampidiro eto ihany ny kaody avy amin’i Neon. Aza alefa amin’ny chat.";
    otp.focus();
    verify.onclick = async () => {
      if (verify.disabled || !otp.reportValidity()) return;
      verify.disabled = true;
      resend.disabled = true;
      try {
        const signed = await auth.signIn.emailOtp({ email: address, otp: otp.value.trim() });
        otp.value = "";
        if (signed.error) {
          message.textContent = "Tsy nekena ilay kaody. Ampiasao ny kaody farany voaray na mangataha vaovao.";
          verify.disabled = false; resend.disabled = Date.now() < allowedAt;
          return;
        }
        email.value = "";
        el("codeStep").hidden = true;
        if (switching) {
          // This is a standalone Neon login. It has no client, signed query
          // or callback and must never grant or continue an OAuth request.
          const active = await currentSession(auth);
          if (!active?.user?.id || active.user.emailVerified !== true ||
              active.user.email?.toLowerCase() !== address.toLowerCase()) {
            return fail("Tsy voamarina ilay kaonty vaovao. Aza ampifandraisina amin’ny ChatGPT aloha.");
          }
          el("heading").textContent = "Voamarina ny kaonty QA";
          message.textContent = "Ao amin’ny Nanou Browser Free QA ao ChatGPT, fidio ny Connect another account. Hamarino ny zo alohan’ny hanekena.";
          return;
        }
        message.textContent = "Manohy ny fidirana ao amin’ny ChatGPT…";
        // Let the SDK perform its signed redirect. No URL from a form is used.
        if (!signed.data?.redirect) {
          const next = await auth.oauth2.continue({ selected: true });
          if (next.error) fail();
        }
      } catch {
        otp.value = "";
        if (el("codeStep").hidden) return fail();
        message.textContent = "Tsy nekena na tsy voamarina ilay kaody. Ampiasao ny kaody farany voaray na mangataha vaovao.";
        verify.disabled = false; resend.disabled = Date.now() < allowedAt;
      }
    };
  };
  for (const [input, button] of [[email, send], [otp, verify]]) {
    input.onkeydown = event => {
      if (event.key === "Enter" && !event.repeat) button.click();
    };
  }
}
async function start() {
  if (location.pathname === "/") {
    if (location.search || location.hash) return fail();
    const choose = el("switch");
    choose.hidden = false;
    choose.onclick = async () => {
      choose.hidden = true;
      try {
        const cfg = await (await fetch("/auth/config", {cache:"no-store"})).json();
        if (cfg.resource !== location.origin + "/mcp") return fail();
        el("heading").textContent = "Kaonty QA hafa";
        emailLogin(createAuthClient(cfg.issuer), true);
      } catch { fail(); }
    };
    return;
  }
  const query = new URLSearchParams(location.search);
  const one = key => query.getAll(key).length === 1 ? query.get(key) : null;
  if (!one("sig")) return fail();
  if (query.has("error")) {
    if (one("error") === "account_not_linked") {
      return fail("Tsy mifandray amin’ny Google ilay kaonty QA. Mila fanamarinana aloha ilay kaonty efa misy.");
    }
    return fail();
  }
  const cfg = await (await fetch("/auth/config", { cache: "no-store" })).json();
  const scopes = (one("scope") || "").split(/\s+/).filter(Boolean);
  const redirect = new URL(one("redirect_uri"));
  // Neon has a single hosted login and consent UI for this QA issuer.
  // Share only that UI. Each MCP verifier still checks its own exact audience.
  const resource = one("resource");
  const candidate = "https://nanou-browser-oauth-qa-rc1.onrender.com/mcp";
  const rcFlow = location.origin === "https://nanou-browser-oauth-qa.onrender.com" &&
    cfg.issuer === "https://ep-floral-haze-bft0dsbs.neonauth.c-5.us-west-2.aws.neon.tech/nanou_qa_auth/auth" &&
    resource === candidate;
  const path = new URL(cfg.client).pathname;
  const callback = path === "/oauth/client.json"
    ? "https://chatgpt.com/connector_platform_oauth_redirect"
    : "https://chatgpt.com/connector/oauth/" + path.split("/")[2];
  if (one("redirect_uri") !== callback || redirect.href !== callback || one("client_id") !== cfg.client || (!rcFlow && resource !== cfg.resource) ||
      cfg.resource !== location.origin + "/mcp" || redirect.origin !== "https://chatgpt.com" ||
      redirect.username || redirect.password || !scopes.includes("openid") ||
      scopes.some(x => !["openid", "email", "offline_access"].includes(x))) return fail();

  const auth = createAuthClient(cfg.issuer);
  let session;
  try { session = await auth.getSession(); }
  catch { return fail("Tsy tratra ny serivisy fanamarinana session Neon."); }
  if (session.error) return fail("Tsy afaka nanamarina ny session i Neon. Aza mangataka kaody hafa aloha.");
  const signedIn = Boolean(session.data?.user);
  if (location.pathname === "/auth/login") {
    if (signedIn) {
      el("message").textContent = "Manamarina ny fidiranao…";
      const result = await auth.oauth2.continue({ selected: true });
      if (result.error) fail();
      return;
    }
    emailLogin(auth);
    return;
  }
  if (location.pathname !== "/auth/consent") return fail();
  if (!signedIn) return fail("Tsy hita eto ny session Neon. Sokafy indray avy ao amin’ny ChatGPT ny connexion QA.");
  // Only send the pinned public client identifier. Keep the signed query
  // in the SDK flow and never display error bodies, session data or URLs.
  const info = new URL(cfg.issuer + "/oauth2/public-client");
  info.searchParams.set("client_id", cfg.client);
  let client;
  try {
    const response = await fetch(info, {credentials: "include", cache: "no-store", redirect: "error"});
    if (!response.ok) return fail("Tsy azo ny mombamomba ny app avy amin’i Neon (HTTP " + response.status + ").");
    client = await response.json();
  } catch { return fail("Tsy voaray ny mombamomba ny app avy amin’i Neon."); }
  if (!client || client.client_id !== cfg.client) return fail("Tsy mifanaraka amin’ny app ChatGPT QA ny anaran-tsoratra voaray.");
  // Better Auth's public projection omits redirectUris and serializes it as [].
  // For the pinned ChatGPT CIMD only, use its exact, preconfigured callback.
  // Never select a new URI from the query or a conflicting metadata list.
  const listed = client.redirect_uris ?? [];
  if (!Array.isArray(listed)) return fail();
  const destinations = listed.length ? listed : [callback];
  if (!destinations.includes(callback)) return fail("Tsy hita ao amin’ny lisitra ny adiresy hiverenana ao amin’ny ChatGPT.");
  if (destinations.some(uri => uri !== callback)) return fail("Misy adiresy hafa tsy nahazo alalana. Tsy nomena alalana ilay app.");
  const hosts = [redirect.host];
  el("heading").textContent = "Homena alalana ve i ChatGPT?";
  el("message").textContent = "Afaka mampiasa ny navigateur andrana amin’ny anaranao i ChatGPT." +
    (scopes.includes("email") ? " Afaka mahazo ny adiresy mailakao i ChatGPT hanamarinana ny kaontinao." : "") +
    (scopes.includes("offline_access") ? " Afaka manavao ny fidirana na tsy eo aza ianao." : "");
  el("client").textContent = client.client_name || cfg.client;
  el("hosts").textContent = hosts.join(", ");
  el("resource").textContent = resource;
  if (rcFlow) {
    el("message").textContent += " Nanou Browser Free RC1: afaka mamaky example.org sy example.com i ChatGPT. Afaka mitahiry profil voafina 24 ora raha angatahinao. Jereo ny zo eto ambany.";
  }
  el("scopes").textContent = scopes.join(", ");
  el("details").hidden = false;
  // Abandon this request before choosing a different account. Do not log
  // out the owner or revoke an existing connection as a side effect.
  el("switch").hidden = false;
  el("switch").onclick = () => location.replace("/");
  const respond = async accept => {
    const active = await currentSession(auth);
    if (!active?.user?.id || active.user.id !== session.data.user.id ||
        !active.session?.id || active.session.id !== session.data.session?.id) {
      fail("Niova ny session. Avereno avy ao amin’ny ChatGPT ny fangatahana.");
      return {cancelled: true};
    }
    return auth.oauth2.consent({accept});
  };
  bind("allow", () => respond(true));
  bind("deny", () => respond(false));
}
start().catch(() => fail());

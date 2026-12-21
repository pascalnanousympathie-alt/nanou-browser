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
      if (!result || result.error) fail();
    } catch { fail(); }
  };
}
function emailLogin(auth) {
  const message = el("message");
  message.textContent = "Ampiasao ny mailaka nahazo alalana. Handefa kaody indray mandeha i Neon.";
  el("emailStep").hidden = false;
  const send = el("sendCode"), verify = el("verify");
  const email = el("email"), otp = el("otp");
  send.onclick = async () => {
    if (send.disabled || !email.reportValidity()) return;
    send.disabled = true;
    const address = email.value.trim();
    email.readOnly = true;
    try {
      const sent = await auth.emailOtp.sendVerificationOtp({ email: address, type: "sign-in" });
      if (sent.error) return fail("Tsy afaka nandefa kaody i Neon. Avereno avy ao amin’ny ChatGPT rehefa afaka kelikely.");
    } catch { return fail(); }
    el("emailStep").hidden = true;
    el("codeStep").hidden = false;
    message.textContent = "Jereo ny mailakao. Ampidiro eto ihany ny kaody avy amin’i Neon. Aza alefa amin’ny chat.";
    otp.focus();
    verify.onclick = async () => {
      if (verify.disabled || !otp.reportValidity()) return;
      verify.disabled = true;
      try {
        const signed = await auth.signIn.emailOtp({ email: address, otp: otp.value.trim() });
        otp.value = "";
        if (signed.error) {
          message.textContent = "Tsy nekena ilay kaody. Jereo ny mailakao na manomboha fidirana vaovao.";
          verify.disabled = false;
          return;
        }
        email.value = "";
        el("codeStep").hidden = true;
        message.textContent = "Manohy ny fidirana ao amin’ny ChatGPT…";
        // Let the SDK perform its signed redirect. No URL from a form is used.
        if (!signed.data?.redirect) {
          const next = await auth.oauth2.continue({ selected: true });
          if (next.error) fail();
        }
      } catch {
        otp.value = "";
        if (el("codeStep").hidden) return fail();
        message.textContent = "Tsy nekena na tsy voamarina ilay kaody. Hamarino ny kaody sy ny fifandraisana.";
        verify.disabled = false;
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
  if (location.pathname === "/") return;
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
    emailLogin(auth);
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
  bind("switch", async () => {
    // End this QA login only. Start a fresh signed request from ChatGPT.
    const result = await auth.signOut();
    if (!result.error) fail("Nivoaka tao amin’ny Nanou QA ianao. Sokafy indray ny connexion ao amin’ny ChatGPT raha hampiasa kaonty hafa.");
    return result;
  });
  bind("allow", () => auth.oauth2.consent({ accept: true }));
  bind("deny", () => auth.oauth2.consent({ accept: false }));
}
start().catch(() => fail());

"use strict";

const $ = (id) => document.getElementById(id);
let dutch = navigator.language.toLowerCase().startsWith("nl");
try {
  const preferred = localStorage.getItem("relay.settings.language");
  if (preferred) dutch = preferred === "nl";
} catch { /* private browsing */ }
const t = (en, nl) => dutch ? nl : en;
const group = {
  chat: "agents", anthropic: "agents", audio: "speech", stt: "speech",
  tts: "speech", eleven: "speech", inbound: "tools", mcp: "tools", identity: "tools",
};
let active = "all", data, keys, busy = false;

function node(tag, label, cls) {
  const el = document.createElement(tag);
  if (label !== undefined) el.textContent = label;
  if (cls) el.className = cls;
  return el;
}

function status(item) {
  return {
    missing: t("Setup needed", "Nog instellen"),
    configured: t("Configured", "Ingesteld"),
    unverified: t("Pairing not verified", "Koppeling niet getest"),
    installed: t("Package installed", "Pakket geïnstalleerd"),
    device: window.speechSynthesis ? t("Browser supported", "Browser ondersteund") : t("Unavailable", "Niet beschikbaar"),
    authorize: t("Sign in", "Inloggen"),
    renew: t("Reconnect", "Opnieuw koppelen"),
    token: t("OAuth token present", "OAuth-token aanwezig"),
    key: t("Server key missing", "Serversleutel ontbreekt"),
    client: t("OAuth not enabled", "OAuth niet actief"),
  }[item.status];
}

function explanation(item) {
  const setup = {
    musemcp: t("Muse through the muse-mcp service on this server. Add its secret under Keys if it is missing.",
      "Muse via de muse-mcp-dienst op deze server. Ontbreekt het geheim, vul het dan in bij Sleutels."),
    muse: t("Install Muse Gadget SDK and pair on the server. Check pairing with musegadget doctor.",
      "Installeer Muse Gadget SDK en koppel op de server. Controleer met musegadget doctor."),
    native: t("Requires a paired Python SDK, MUSE_VM_ID and voice admission from Muse.",
      "Vereist de gekoppelde Python-SDK, MUSE_VM_ID en spraaktoegang van Muse."),
    gpt: t("Set OPENAI_API_KEY on the server for GPT chat. API usage is billed separately.",
      "Stel OPENAI_API_KEY op de server in voor GPT-chat. API-gebruik kost apart geld."),
    claude: t("Set ANTHROPIC_API_KEY and optionally CLAUDE_MODEL. Separate from Claude.ai chats.",
      "Stel ANTHROPIC_API_KEY en eventueel CLAUDE_MODEL in. Staat los van Claude.ai-chats."),
    hermes: t("Set HERMES_URL to the chat endpoint on the server. Add HERMES_KEY if required.",
      "Stel op de server HERMES_URL in voor chat. Voeg zo nodig HERMES_KEY toe."),
    audio: t("Transcription, voices and Realtime use OPENAI_API_KEY. Separate API billing applies.",
      "Transcriptie, stemmen en Realtime gebruiken OPENAI_API_KEY. Hiervoor betaal je apart."),
    whisper: t("Local recognition with faster-whisper. WHISPER_MODEL may download on first use.",
      "Lokale herkenning met faster-whisper. Eerste gebruik kan WHISPER_MODEL downloaden."),
    piper: t("Local speech requires Piper, FFmpeg and PIPER_VOICES with model and JSON files. Voices: ",
      "Lokale spraak vereist Piper, FFmpeg en PIPER_VOICES met model- en JSON-bestanden. Stemmen: ") + item.count,
    device: t("Playback uses a local voice for the selected language. Without a match, text only.",
      "Afspelen gebruikt een lokale stem in de gekozen taal. Zonder passende stem krijg je alleen tekst."),
    inbound: t("For trusted clients at /mcp/. Set MCP_TOKEN_SHA256 on the server. Not an OAuth gateway.",
      "Voor vertrouwde clients op /mcp/. Stel MCP_TOKEN_SHA256 op de server in. Geen OAuth-gateway."),
    oidc: t("Owner sign-in only, not API access. Register /callback and set OPENAI_CLIENT_ID and OWNER_EMAIL.",
      "Alleen eigenaarlogin, geen API-toegang. Registreer /callback en stel OPENAI_CLIENT_ID en OWNER_EMAIL in."),
  };
  if (item.setup !== "provider") return setup[item.setup];
  if (item.status === "client")
    return t("Check demo mode, OAuth registration and client credentials on the server.",
      "Controleer demomodus, OAuth-registratie en clientgegevens op de server.");
  if (item.status === "key")
    return t("Set the operator-defined environment variable or select an available server key.",
      "Stel de vastgelegde omgevingsvariabele in of kies een beschikbare serversleutel.");
  if (item.oauth)
    return t("Sign in with this provider. Sign-out or a server restart clears the local token.",
      "Log bij deze dienst in. Uitloggen of herstarten van de server wist het lokale token.");
  return {
    mcp: t("Outgoing MCP: one server-approved tool.", "Uitgaande MCP: één vooraf toegestane tool."),
    chat: t("Chat Completions · Messages go to the selected service.", "Chat Completions · Berichten gaan naar de gekozen dienst."),
    anthropic: t("Anthropic Messages · Separate from Claude.ai history.", "Anthropic Messages · Los van je Claude.ai-geschiedenis."),
    stt: t("Speech to text · Receives audio.", "Spraak naar tekst · Ontvangt audio."),
    tts: t("Text to speech · Receives replies.", "Tekst naar spraak · Ontvangt antwoorden."),
    eleven: t("ElevenLabs · Receives replies. Requires PCM output.", "ElevenLabs · Ontvangt antwoorden. Vereist PCM-uitvoer."),
  }[item.kind];
}

function selector(box, label) {
  const el = node("label", label), input = node("select");
  el.append(input);
  box.append(el);
  return input;
}

function choices(item, card) {
  const box = node("form", undefined, "choices");
  let model, key;
  if (item.models.length > 1) {
    model = selector(box, "Model");
    for (const name of item.models) model.add(new Option(name, name, false, name === item.model));
  }
  if (item.keys.length > 1) {
    key = selector(box, t("Server key", "Serversleutel"));
    for (const k of item.keys) {
      const label = (k.index ? t("Key ", "Sleutel ") + (k.index + 1) : t("Default", "Standaard")) +
        (!k.available ? t(" (missing)", " (ontbreekt)") : "");
      const option = new Option(label, k.index, false, k.selected);
      option.disabled = !k.available;
      key.add(option);
    }
  }
  if (!model && !key) return;
  const save = node("button", t("Apply", "Toepassen"));
  const changes = () => {
    const body = {};
    if (model && model.value !== item.model) body.model = model.value;
    if (key && !item.keys[Number(key.value)]?.selected) body.key = Number(key.value);
    return body;
  };
  save.disabled = true;
  box.onchange = () => { save.disabled = !Object.keys(changes()).length; };
  box.onsubmit = (e) => {
    e.preventDefault();
    if (!save.disabled && confirm(t("Apply these choices and clear the local chat context for this service?",
      "Keuzes toepassen en de lokale chatcontext voor deze dienst wissen?")))
      load({ id: item.id, ...changes() });
  };
  box.append(save);
  card.append(box);
}

function card(item) {
  const el = node("article"), top = node("div", undefined, "head");
  const needsSetup = ["missing", "key", "client", "authorize", "renew", "unverified"].includes(item.status);
  top.append(node("h3", item.label), node("span", status(item), needsSetup ? "status todo" : "status"));
  el.append(top, node("p", explanation(item)));
  if (item.model && (data.demo || item.models.length < 2)) el.append(node("p", "Model · " + item.model, "meta"));
  if (data.demo || !item.id) return el;
  choices(item, el);
  if (item.oauth && /^route[0-9]+$/.test(item.oauth)) {
    const links = node("div", undefined, "links");
    const link = node("a", item.forget ? t("Reconnect", "Opnieuw koppelen") : t("Connect", "Koppelen"), "connect");
    link.href = "/connect/" + item.oauth;
    links.append(link);
    if (item.forget) {
      const forget = node("button", t("Disconnect locally", "Lokaal loskoppelen"), "forget");
      forget.onclick = () => {
        if (confirm(t("Forget the token for all sessions? Access at the provider is not revoked.",
          "Token voor alle sessies vergeten? Toegang bij de dienst blijft bestaan.")))
          load({ id: item.id, action: "forget" });
      };
      links.append(forget);
    }
    el.append(links);
  }
  return el;
}

const keyLabels = {
  OPENAI_API_KEY: "OpenAI API", ANTHROPIC_API_KEY: "Anthropic API", ELEVENLABS_KEY: "ElevenLabs",
  HERMES_KEY: "Hermes", MUSE_MCP_SECRET: "muse-mcp",
};

function keySection() {
  const section = node("section"), list = node("div", undefined, "cards");
  section.append(node("h2", t("Keys", "Sleutels")));
  section.append(node("p", t(
    "Keys are stored encrypted on this server and never shown again. Saving or removing one asks for a new code from your authenticator app.",
    "Sleutels worden versleuteld op deze server bewaard en nooit meer getoond. Opslaan of verwijderen vraagt een nieuwe code uit je authenticator-app."), "meta"));
  for (const k of keys.keys) {
    const el = node("article"), top = node("div", undefined, "head");
    const state = k.source === "unreadable" ? t("Unreadable, enter again", "Onleesbaar, opnieuw invullen")
      : k.source === "app" ? t("Saved in app", "Opgeslagen in app")
      : k.source === "server" ? t("Set on server", "Ingesteld op server") : t("Not set", "Niet ingesteld");
    top.append(node("h3", keyLabels[k.name] || k.name), node("span", state, k.source && k.source !== "unreadable" ? "status" : "status todo"));
    el.append(top, node("p", k.name, "meta"));
    if (k.updated) el.append(node("p", t("Changed ", "Gewijzigd ") + new Date(k.updated * 1000).toLocaleString(dutch ? "nl-NL" : "en-GB", { day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit", hour12: false }), "meta"));
    if (!keys.demo) {
      const form = node("form", undefined, "choices");
      const valueLabel = node("label", t("New key", "Nieuwe sleutel")), value = node("input");
      value.type = "password"; value.autocomplete = "off"; value.spellcheck = false; value.maxLength = 4096;
      valueLabel.append(value);
      const codeLabel = node("label", t("Code", "Code")), code = node("input");
      code.inputMode = "numeric"; code.autocomplete = "one-time-code"; code.pattern = "[0-9]{6}"; code.maxLength = 6; code.required = true;
      codeLabel.append(code);
      const save = node("button", t("Save", "Opslaan"));
      form.append(valueLabel, codeLabel, save);
      form.onsubmit = (e) => {
        e.preventDefault();
        if (!value.value) return;
        const body = { name: k.name, value: value.value.trim(), code: code.value };
        value.value = "";
        load(null, body);
      };
      el.append(form);
      if (k.source === "app" || k.source === "unreadable") {
        const remove = node("button", t("Remove from app", "Uit app verwijderen"), "forget");
        remove.onclick = () => {
          const c = prompt(t("Code from your authenticator app to remove this key:", "Code uit je authenticator-app om deze sleutel te verwijderen:"));
          if (c) load(null, { name: k.name, value: null, code: c.trim() });
        };
        el.append(remove);
      }
    }
    list.append(el);
  }
  section.append(list);
  return section;
}

function render() {
  document.documentElement.lang = dutch ? "nl" : "en";
  $("title").textContent = t("Connections", "Koppelingen");
  document.title = $("title").textContent + " · RelaySynergy";
  $("switch").lang = dutch ? "en" : "nl";
  $("switch").textContent = t("Nederlands", "English");
  $("subtitle").textContent = t("These checks read local configuration only. No messages, audio or test calls are sent.",
    "Deze controle leest alleen de lokale instellingen. Er worden geen berichten, audio of testverzoeken verstuurd.");
  $("refresh").textContent = t("Refresh", "Verversen");
  $("footer").textContent = t("Add keys under Keys; add trusted providers and MCP tools on the server, then restart. Changes take effect on the next request and clear this provider’s local chat context across sessions.",
    "Vul sleutels in bij Sleutels; voeg vertrouwde diensten en MCP-tools op de server toe en herstart. Wijzigingen gelden vanaf het volgende verzoek en wissen de lokale chatcontext voor deze dienst in alle sessies.");
  $("actions").hidden = !data;
  $("services").replaceChildren();
  $("categories").replaceChildren();
  $("demo").hidden = !data?.demo;
  $("demo").textContent = t("Demo · Read-only. External providers are disabled.", "Demo · Alleen lezen. Externe diensten zijn uitgeschakeld.");
  if (!data) return;
  const titles = {
    all: t("All", "Alles"), agents: t("AI agents", "AI-agents"),
    speech: t("Speech & voices", "Spraak en stemmen"), tools: t("MCP & sign-in", "MCP en inloggen"),
    keys: t("Keys", "Sleutels"),
  };
  for (const [id, title] of Object.entries(titles)) {
    const button = node("button", title);
    button.setAttribute("aria-pressed", String(id === active));
    button.onclick = () => {
      active = id;
      render();
      $("categories").querySelector('[aria-pressed="true"]').focus();
    };
    $("categories").append(button);
    if (id === "all" || (active !== "all" && active !== id)) continue;
    if (id === "keys") { if (keys) $("services").append(keySection()); continue; }
    const section = node("section"), list = node("div", undefined, "cards");
    section.append(node("h2", title), list);
    for (const item of data.services) if (group[item.kind] === id) list.append(card(item));
    $("services").append(section);
  }
}

async function load(body, keyBody) {
  if (busy) return;
  busy = true;
  $("actions").inert = $("services").inert = $("switch").disabled = true;
  $("notice").dataset.error = "false";
  $("notice").textContent = t("Checking…", "Controleren…");
  try {
    if (keyBody) {
      const response = await fetch("/api/keys", {
        method: "POST", headers: { "Content-Type": "application/json", "X-Relay": "1" },
        body: JSON.stringify(keyBody),
      });
      if (!response.ok) throw response;
    }
    if (body) {
      const response = await fetch("/api/settings", {
        method: "POST", headers: { "Content-Type": "application/json", "X-Relay": "1" },
        body: JSON.stringify(body),
      });
      if (!response.ok) throw response;
    }
    const response = await fetch("/api/settings", { cache: "no-store" });
    if (!response.ok) throw response;
    data = await response.json();
    const keyResponse = await fetch("/api/keys", { cache: "no-store" });
    keys = keyResponse.ok ? await keyResponse.json() : null;
    render();
    $("notice").textContent = body || keyBody ? t("Saved.", "Opgeslagen.") : "";
  } catch (e) {
    if (e.status === 401) {
      data = null;
      render();
      $("notice").replaceChildren(node("a", t("Sign in to manage connections", "Log in om koppelingen te beheren")));
      $("notice").firstChild.href = "/";
    } else if (keyBody && e.status === 403) {
      $("notice").dataset.error = "true";
      $("notice").textContent = t("Code not accepted. Wait for a new code and try again.", "Code niet geaccepteerd. Wacht op een nieuwe code en probeer opnieuw.");
    } else if (keyBody && e.status === 400) {
      $("notice").dataset.error = "true";
      $("notice").textContent = t("Key not accepted. Paste it without spaces or line breaks.", "Sleutel niet geaccepteerd. Plak hem zonder spaties of regeleinden.");
    } else {
      $("notice").dataset.error = "true";
      $("notice").textContent = t("Could not confirm settings. Refresh before retrying.", "Instellingen niet bevestigd. Ververs voor je het opnieuw probeert.");
      $("actions").hidden = false;
    }
  } finally {
    busy = false;
    $("actions").inert = $("services").inert = $("switch").disabled = false;
  }
}
$("refresh").onclick = () => load();
$("switch").onclick = () => {
  dutch = !dutch;
  try { localStorage.setItem("relay.settings.language", dutch ? "nl" : "en"); } catch { /* private browsing */ }
  render();
  if (!data) load();
};
window.addEventListener("pageshow", (e) => { if (e.persisted) load(); });
render();
load();

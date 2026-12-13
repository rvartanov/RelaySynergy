"use strict";

const $ = (id) => document.getElementById(id);
let dutch = navigator.language.toLowerCase().startsWith("nl");
let languageLoaded = false;
const t = (en, nl) => dutch ? nl : en;
const group = {
  chat: "agents", anthropic: "agents", mcp: "agents", audio: "speech", stt: "speech",
  tts: "speech", eleven: "speech", inbound: "access", identity: "access",
};
const TODO = ["missing", "key", "client", "authorize", "renew", "unverified"];
let data, keys, busy = false, opened = null;
const shown = new Set();

function node(tag, label, cls) {
  const el = document.createElement(tag);
  if (label !== undefined) el.textContent = label;
  if (cls) el.className = cls;
  return el;
}

const two = (n) => String(n).padStart(2, "0");
function when(seconds) {
  const d = new Date(seconds * 1000);
  return `${two(d.getDate())}-${two(d.getMonth() + 1)}-${d.getFullYear()} ${two(d.getHours())}:${two(d.getMinutes())}`;
}

function status(item) {
  return {
    missing: t("Setup needed", "Nog instellen"),
    configured: t("Ready", "Klaar"),
    unverified: t("Pairing not verified", "Koppeling niet getest"),
    installed: t("Package installed", "Pakket geïnstalleerd"),
    device: window.speechSynthesis ? t("Browser supported", "Browser ondersteund") : t("Unavailable", "Niet beschikbaar"),
    authorize: t("Sign in", "Inloggen"),
    renew: t("Reconnect", "Opnieuw koppelen"),
    token: t("Signed in", "Ingelogd"),
    key: t("Key missing", "Sleutel ontbreekt"),
    client: t("OAuth not enabled", "OAuth niet actief"),
  }[item.status];
}

function explanation(item) {
  const setup = {
    musemcp: t("Muse through the muse-mcp service on this server. Its secret is below.",
      "Muse via de muse-mcp-dienst op deze server. Het geheim staat hieronder."),
    muse: t("Install Muse Gadget SDK and pair on the server. Check pairing with musegadget doctor.",
      "Installeer Muse Gadget SDK en koppel op de server. Controleer met musegadget doctor."),
    native: t("Requires a paired Python SDK, MUSE_VM_ID and voice admission from Muse.",
      "Vereist de gekoppelde Python-SDK, MUSE_VM_ID en spraaktoegang van Muse."),
    gpt: t("Add an OpenAI API key for GPT below. It is separate from the voice key. API usage is billed separately.",
      "Voeg hieronder een OpenAI API-sleutel voor GPT toe. Die staat los van de stemsleutel. API-gebruik kost apart geld."),
    claude: t("Add an Anthropic API key below. Separate from Claude.ai chats.",
      "Voeg hieronder een Anthropic API-sleutel toe. Staat los van Claude.ai-chats."),
    hermes: t("Hermes also needs HERMES_URL on the server. Add a key below if it asks for one.",
      "Hermes heeft ook HERMES_URL op de server nodig. Voeg hieronder een sleutel toe als die erom vraagt."),
    audio: t("Transcription, voices and live conversations use the OpenAI API key. Pick the models below. Separate API billing applies.",
      "Transcriptie, stemmen en live gesprekken gebruiken de OpenAI API-sleutel. Kies hieronder de modellen. Hiervoor betaal je apart."),
    whisper: t("Local recognition on this server. A larger model is more accurate but slower.",
      "Lokale herkenning op deze server. Een groter model is nauwkeuriger maar trager."),
    piper: t("Local speech with Piper. Voices installed: ", "Lokale spraak met Piper. Geïnstalleerde stemmen: ") + item.count + ". " +
      t("Pick the voice in the studio.", "De stem kies je in de studio."),
    device: t("Playback uses a local voice for the selected language. Without a match, text only.",
      "Afspelen gebruikt een lokale stem in de gekozen taal. Zonder passende stem krijg je alleen tekst."),
    inbound: t("For trusted clients at /mcp/. Set MCP_TOKEN_SHA256 on the server. Not an OAuth gateway.",
      "Voor vertrouwde clients op /mcp/. Stel MCP_TOKEN_SHA256 op de server in. Geen OAuth-gateway."),
    oidc: t("Owner sign-in only, not API access. Register /callback and set OPENAI_CLIENT_ID and OWNER_EMAIL.",
      "Alleen eigenaarlogin, geen API-toegang. Registreer /callback en stel OPENAI_CLIENT_ID en OWNER_EMAIL in."),
  };
  if (item.setup !== "provider") return setup[item.setup];
  if (item.status === "client")
    return t("Sign-in with this service needs OAuth client details on the server.",
      "Inloggen bij deze dienst vraagt OAuth-clientgegevens op de server.");
  if (item.oauth)
    return t("Sign in with this service. Signing out or a server restart clears the local token.",
      "Log in bij deze dienst. Uitloggen of herstarten van de server wist het lokale token.");
  return {
    mcp: t("Outgoing MCP: one server-approved tool.", "Uitgaande MCP: één vooraf toegestane tool."),
    chat: t("Messages go to this service.", "Berichten gaan naar deze dienst."),
    anthropic: t("Separate from your Claude.ai history.", "Los van je Claude.ai-geschiedenis."),
    stt: t("Speech to text · Receives audio.", "Spraak naar tekst · Ontvangt audio."),
    tts: t("Text to speech · Receives replies.", "Tekst naar spraak · Ontvangt antwoorden."),
    eleven: t("ElevenLabs · Receives replies.", "ElevenLabs · Ontvangt antwoorden."),
  }[item.kind];
}

const keyTitles = {
  OPENAI_API_KEY: t("OpenAI voice", "OpenAI stem"), OPENAI_CHAT_KEY: t("OpenAI agent (GPT)", "OpenAI agent (GPT)"), ANTHROPIC_API_KEY: "Anthropic API", ELEVENLABS_KEY: "ElevenLabs",
  HERMES_KEY: "Hermes", MUSE_MCP_SECRET: "muse-mcp",
};
const keyName = (k, i) => k.label || t("Key ", "Sleutel ") + (i + 1);

function activeLabel(name) {
  const entry = keys?.names.find((e) => e.name === name);
  if (!entry || entry.blocked || !entry.active) return null;
  if (entry.active === "server") return t("server key", "serversleutel");
  const i = entry.items.findIndex((k) => k.id === entry.active);
  return i < 0 ? null : keyName(entry.items[i], i);
}

function summaryLine(item) {
  const parts = [];
  if (item.model) parts.push(item.model);
  if (item.via && item.id === "pref:muse") parts.push(viaNames()[item.via.value]);
  for (const o of item.options || []) parts.push(valueNames()[o.value] || o.value);
  for (const name of item.env) {
    const label = activeLabel(name);
    if (label) parts.push(label);
  }
  return parts.join(" · ");
}

function choices(item, box) {
  const form = node("form", undefined, "choices");
  let model, slot;
  const select = (label) => {
    const el = node("label", label), input = node("select");
    el.append(input);
    form.append(el);
    return input;
  };
  if (item.models.length > 1) {
    model = select("Model");
    for (const name of item.models) model.add(new Option(name, name, false, name === item.model));
  }
  if (item.slots.length > 1) {
    slot = select(t("Key name", "Sleutelnaam"));
    for (const k of item.slots) {
      const option = new Option(item.env[k.index] || String(k.index + 1), k.index, false, k.selected);
      if (!k.available) {
        option.disabled = true;
        option.text += t(" (no key yet)", " (nog geen sleutel)");
      }
      slot.add(option);
    }
  }
  if (!model && !slot) return;
  const save = node("button", t("Save", "Opslaan"));
  const changes = () => {
    const body = {};
    if (model && model.value !== item.model) body.model = model.value;
    if (slot && !item.slots[Number(slot.value)]?.selected) body.key = Number(slot.value);
    return body;
  };
  save.disabled = true;
  form.onchange = () => { save.disabled = !Object.keys(changes()).length; };
  form.onsubmit = (e) => {
    e.preventDefault();
    if (!save.disabled) load({ settings: { id: item.id, ...changes() } },
      t("Saved. Earlier chat context for this service was cleared.", "Opgeslagen. De eerdere chatcontext van deze dienst is gewist."));
  };
  form.append(save);
  box.append(form);
}

function reasonText(code) {
  return {
    "provider-no-oauth": t("This service offers no OAuth sign-in for API use.", "Deze dienst biedt geen OAuth-inlog voor API-gebruik."),
    "provider-no-mcp": t("This service has no MCP connection for chat.", "Deze dienst heeft geen MCP-koppeling voor chat."),
    "provider-no-api": t("Muse has no public API.", "Muse heeft geen openbare API."),
    "provider-fixed": t("Set on the server; another way needs a new route there.", "Vastgelegd op de server; een andere manier vraagt daar een nieuwe route."),
    "muse-mcp-missing": t("muse-mcp is not set up on the server.", "muse-mcp is niet ingesteld op de server."),
    "muse-sdk-missing": t("Muse Gadget SDK is not installed on the server.", "Muse Gadget SDK is niet geïnstalleerd op de server."),
    "not-downloaded": t("Not downloaded yet.", "Nog niet gedownload."),
    "downloading": t("Downloading… refresh in a minute.", "Bezig met downloaden… ververs over een minuut."),
    "download-failed": t("Download failed. Try again.", "Downloaden mislukt. Probeer opnieuw."),
  }[code] || code;
}

const viaNames = () => ({
  api: t("API key", "API-sleutel"), oauth: "OAuth", mcp: "MCP", sdk: t("Local SDK", "Lokale SDK"),
});
const fieldNames = () => ({
  model: t("Model size", "Modelgrootte"), stt_model: t("Speech to text", "Spraak naar tekst"),
  tts_model: t("Text to speech", "Tekst naar spraak"), realtime_model: t("Live (Realtime)", "Live (Realtime)"),
  speed: t("Speaking pace", "Spreektempo"), chat: t("Chat", "Chat"),
});
const valueNames = () => ({
  slow: t("Slow", "Langzaam"), normal: t("Normal", "Normaal"), fast: t("Fast", "Snel"),
});
const speedHints = () => ({
  fastest: t("fastest", "snelst"), fast: t("fast", "snel"), balanced: t("balanced", "gemiddeld"),
  slow: t("slow, more accurate", "traag, nauwkeuriger"), slowest: t("slowest, most accurate", "traagst, nauwkeurigst"),
});

function radios(item, legend, choices, current, onpick, extra) {
  const set = node("fieldset", undefined, "keys");
  set.append(node("legend", legend));
  for (const c of choices) {
    const row = node("div", undefined, "key"), pick = node("label", undefined, "pick");
    const input = node("input");
    input.type = "radio";
    input.name = itemId(item) + "-" + legend;
    input.value = c.value;
    input.checked = c.value === current;
    input.disabled = !c.available || data.demo || !onpick;
    if (onpick) input.onchange = () => onpick(c.value);
    const label = node("span", c.label);
    if (c.value === current) label.append(node("span", t("Active", "Actief"), "tag"));
    pick.append(input, label);
    row.append(pick);
    if (c.reason) row.append(node("span", reasonText(c.reason), "meta"));
    if (extra) extra(c, row);
    set.append(row);
  }
  return set;
}

// Ways a service can never offer are left out; only a temporary gap stays greyed with its reason.
const NEVER = ["provider-no-oauth", "provider-no-mcp", "provider-no-api", "provider-fixed"];

function viaBlock(item, box) {
  if (!item.via) return;
  const names = viaNames();
  const choices = item.via.choices
    .filter((c) => !NEVER.includes(c.reason))
    .map((c) => ({ ...c, label: names[c.value] }));
  if (choices.length < 2) {
    box.append(node("p", t("Connection", "Koppeling") + " · " + names[item.via.value], "meta"));
    return;
  }
  const pick = item.id === "pref:muse"
    ? (value) => load({ settings: { id: item.id, field: "via", value } },
      t("Connection changed.", "Koppeling gewijzigd."))
    : null;
  box.append(radios(item, t("Connection", "Koppeling"), choices, item.via.value, pick));
}

function optionBlocks(item, box) {
  const names = fieldNames(), values = valueNames(), hints = speedHints();
  for (const o of item.options || []) {
    const choices = o.choices.map((c) => ({
      ...c,
      label: c.hint?.size === "server" ? `${c.value} · ${t("set on the server", "ingesteld op de server")}`
        : c.hint ? `${c.value} · ${c.hint.size} · ${hints[c.hint.speed] || c.hint.speed}` : values[c.value] || c.value,
    }));
    const extra = item.download && o.field === "model"
      ? (c, row) => {
        if (c.available || c.reason === "downloading" || data.demo) return;
        const get = node("button", t("Download", "Downloaden"), "quiet");
        get.type = "button";
        get.setAttribute("aria-label", t("Download ", "Download ") + c.value);
        get.onclick = () => load({ settings: { id: item.id, action: "download", value: c.value } },
          t("Download started. Refresh in a minute.", "Downloaden gestart. Ververs over een minuut."));
        row.append(get);
      }
      : null;
    box.append(radios(item, names[o.field] || o.field, choices, o.value,
      (value) => load({ settings: { id: item.id, field: o.field, value } }, t("Saved.", "Opgeslagen.")), extra));
  }
}

const MODEL_KEYS = ["OPENAI_CHAT_KEY", "ANTHROPIC_API_KEY", "OPENAI_API_KEY"];

// Each key carries its own model choices; switching the active key switches them too.
function keyModels(name, k, box) {
  const fields = Object.keys(k.models || {});
  if (!fields.length) return;
  const names = { ...fieldNames(), model: "Model" };
  const form = node("div", undefined, "choices models");
  for (const field of fields) {
    const label = node("label", names[field] || field), select = node("select");
    const offered = [...new Set([k.models[field], k.defaults?.[field], ...(k.catalog?.[field] || [])].filter(Boolean))];
    for (const m of offered) select.add(new Option(m, m, false, m === k.models[field]));
    select.disabled = keys.demo || !k.readable;
    select.onchange = () => load({ keys: { action: "model", name, id: k.id, field, model: select.value } },
      t("Model saved for this key.", "Model opgeslagen voor deze sleutel."));
    label.append(select);
    form.append(label);
  }
  if (!keys.demo && k.readable) {
    const refresh = node("button", t("Fetch models", "Modellen ophalen"), "quiet");
    refresh.type = "button";
    refresh.onclick = () => load({ keys: { action: "models", name, id: k.id } },
      t("Model list updated.", "Modellenlijst bijgewerkt."));
    form.append(refresh);
  }
  box.append(form);
  if (k.fetched) box.append(node("p", t("Models fetched ", "Modellen opgehaald ") + when(k.fetched), "meta"));
}

function keyBlock(name, item, box) {
  const entry = keys?.names.find((e) => e.name === name);
  if (!entry) return;
  const set = node("fieldset", undefined, "keys");
  set.append(node("legend", (keyTitles[name] || name) + " · " + t("keys", "sleutels")));
  const users = data.services.filter((s) => s !== item && s.env.includes(name)).map((s) => s.label);
  if (users.length) set.append(node("p", t("Also used by: ", "Ook gebruikt door: ") + users.join(", "), "meta"));
  if (entry.blocked)
    set.append(node("p", t("The active key cannot be read. Pick another one or add it again.",
      "De actieve sleutel is onleesbaar. Kies een andere of voeg hem opnieuw toe."), "warn"));
  const radio = (id, disabled) => {
    const input = node("input");
    input.type = "radio";
    input.name = "active-" + itemId(item) + "-" + name;
    input.value = id;
    input.checked = entry.active === id;
    input.disabled = disabled || keys.demo;
    input.onchange = () => load({ keys: { action: "select", name, id } },
      t("Active key changed. Earlier chat context was cleared.", "Actieve sleutel gewijzigd. Eerdere chatcontext is gewist."));
    return input;
  };
  entry.items.forEach((k, i) => {
    const row = node("div", undefined, "key"), pick = node("label", undefined, "pick");
    const name_ = node("span", keyName(k, i));
    if (entry.active === k.id && !entry.blocked) name_.append(node("span", t("Active", "Actief"), "tag"));
    pick.append(radio(k.id, !k.readable), name_);
    const value = node("code", undefined, "value");
    if (!k.readable) value.textContent = t("Unreadable, add it again", "Onleesbaar, voeg opnieuw toe");
    else if (k.value === null) value.textContent = "•".repeat(8);
    else value.textContent = shown.has(k.id) ? k.value : "•".repeat(8) + k.value.slice(-4);
    row.append(pick, value);
    if (k.at) row.append(node("span", t("Added ", "Toegevoegd ") + when(k.at), "meta"));
    if (!keys.demo) {
      const tools = node("span", undefined, "row-actions");
      if (k.readable && k.value !== null) {
        const show = node("button", shown.has(k.id) ? t("Hide", "Verberg") : t("Show", "Toon"), "quiet");
        show.type = "button";
        show.setAttribute("aria-label", (shown.has(k.id) ? t("Hide ", "Verberg ") : t("Show ", "Toon ")) + keyName(k, i));
        show.onclick = () => {
          // Update in place: never re-render, so typed fields elsewhere keep their text.
          const open = !shown.has(k.id);
          open ? shown.add(k.id) : shown.delete(k.id);
          value.textContent = open ? k.value : "•".repeat(8) + k.value.slice(-4);
          show.textContent = open ? t("Hide", "Verberg") : t("Show", "Toon");
          show.setAttribute("aria-label", (open ? t("Hide ", "Verberg ") : t("Show ", "Toon ")) + keyName(k, i));
        };
        tools.append(show);
      }
      const remove = node("button", t("Remove", "Verwijder"), "quiet");
      remove.type = "button";
      remove.setAttribute("aria-label", t("Remove ", "Verwijder ") + keyName(k, i));
      remove.onclick = () => {
        if (confirm(t(`Remove "${keyName(k, i)}"? It cannot be restored.`, `"${keyName(k, i)}" verwijderen? Dit kun je niet terugdraaien.`)))
          load({ keys: { action: "remove", name, id: k.id } }, t("Key removed.", "Sleutel verwijderd."));
      };
      tools.append(remove);
      row.append(tools);
    }
    set.append(row);
    keyModels(name, k, set);
  });
  if (entry.server) {
    const row = node("div", undefined, "key"), pick = node("label", undefined, "pick");
    const label = node("span", t("Set on the server", "Ingesteld op de server"));
    if (entry.active === "server") label.append(node("span", t("Active", "Actief"), "tag"));
    pick.append(radio("server", false), label);
    row.append(pick);
    set.append(row);
  }
  if (!entry.items.length && !entry.server) set.append(node("p", t("No key yet.", "Nog geen sleutel."), "meta"));
  if (!keys.demo && !entry.stale) {
    const form = node("form", undefined, "choices add");
    const labelBox = node("label", t("Name (optional)", "Naam (optioneel)")), label = node("input");
    label.maxLength = 60;
    label.autocomplete = "off";
    label.placeholder = t("e.g. Work", "bijv. Werk");
    labelBox.append(label);
    const valueBox = node("label", t("Key", "Sleutel")), value = node("input");
    value.autocomplete = "off";
    value.spellcheck = false;
    value.maxLength = 4096;
    value.required = true;
    valueBox.append(value);
    const save = node("button", t("Add", "Toevoegen"));
    form.append(labelBox, valueBox, save);
    form.onsubmit = (e) => {
      e.preventDefault();
      const body = { action: "add", name, label: label.value.trim(), value: value.value.trim() };
      if (!body.value) return;
      load({ keys: body }, t("Key added and active.", "Sleutel toegevoegd en actief."));
    };
    set.append(form);
  }
  box.append(set);
}

function itemId(item) {
  return item.id || item.setup + ":" + item.label;
}

function service(item) {
  const id = itemId(item), el = node("details", undefined, "service");
  el.name = "service";
  el.open = opened === id;
  el.ontoggle = () => {
    if (!el.open) { if (opened === id) opened = null; return; }
    opened = id;
    for (const other of document.querySelectorAll("details.service[open]")) if (other !== el) other.open = false;
  };
  const head = node("summary"), todo = TODO.includes(item.status);
  const icon = node("span", todo ? "!" : "✓", todo ? "icon todo" : "icon");
  icon.setAttribute("role", "img");
  icon.setAttribute("aria-label", status(item));
  icon.title = status(item);
  const text = node("span", undefined, "line");
  text.append(node("strong", item.label));
  const extra = todo ? status(item) : summaryLine(item);
  if (extra) text.append(node("span", extra, "meta"));
  head.append(icon, text);
  el.append(head);
  const body = node("div", undefined, "body");
  body.append(node("p", explanation(item)));
  viaBlock(item, body);
  optionBlocks(item, body);
  if (item.id && !item.id.startsWith("pref:") && !data.demo) choices(item, body);
  else if (item.model) body.append(node("p", "Model · " + item.model, "meta"));
  for (const name of item.env) keyBlock(name, item, body);
  if (item.oauth && /^route[0-9]+$/.test(item.oauth)) {
    const links = node("div", undefined, "links");
    const link = node("a", item.forget ? t("Sign in again", "Opnieuw inloggen") : t("Sign in (OAuth)", "Inloggen (OAuth)"), "connect");
    link.href = "/connect/" + item.oauth;
    links.append(link);
    if (item.forget) {
      const forget = node("button", t("Sign out here", "Hier uitloggen"), "quiet");
      forget.type = "button";
      forget.onclick = () => {
        if (confirm(t("Forget the token for all sessions? Access at the service is not revoked.",
          "Token voor alle sessies vergeten? Toegang bij de dienst blijft bestaan.")))
          load({ settings: { id: item.id, action: "forget" } }, t("Signed out.", "Uitgelogd."));
      };
      links.append(forget);
    }
    body.append(links);
  } else if (item.setup === "provider" && item.status === "client") {
    const off = node("button", t("Sign in (OAuth)", "Inloggen (OAuth)"));
    off.disabled = true;
    off.title = explanation(item);
    body.append(off);
  }
  el.append(body);
  return el;
}

function render() {
  document.documentElement.lang = dutch ? "nl" : "en";
  $("title").textContent = t("Services", "Diensten");
  document.title = $("title").textContent + " · RelaySynergy";
  $("switch").lang = dutch ? "en" : "nl";
  $("switch").textContent = t("Nederlands", "English");
  $("subtitle").textContent = t("Each service with its keys, sign-in and model. Keys are stored encrypted on this server.",
    "Elke dienst met zijn sleutels, inlog en model. Sleutels staan versleuteld op deze server.");
  $("refresh").textContent = t("Refresh", "Verversen");
  $("footer").textContent = t("New services and MCP tools are added on the server. Changes apply from the next request.",
    "Nieuwe diensten en MCP-tools voeg je op de server toe. Wijzigingen gelden vanaf het volgende verzoek.");
  $("actions").hidden = !data;
  $("services").replaceChildren();
  $("demo").hidden = !data?.demo;
  $("demo").textContent = t("Demo · Read-only. External services are disabled.", "Demo · Alleen lezen. Externe diensten zijn uitgeschakeld.");
  if (!data) return;
  const titles = {
    agents: t("AI providers", "AI-aanbieders"),
    speech: t("Voices", "Stemmen"),
  };
  for (const [id, title] of Object.entries(titles)) {
    const section = node("section"), list = node("div", undefined, "list");
    section.append(node("h2", title), list);
    for (const item of data.services) if (group[item.kind] === id) list.append(service(item));
    $("services").append(section);
  }
  $("services").append(accountSection());
  const stale = keys?.names.filter((e) => e.stale && e.items.length) || [];
  if (stale.length) {
    const section = node("section"), list = node("div", undefined, "list");
    section.append(node("h2", t("Keys no longer used", "Sleutels die niet meer gebruikt worden")), list);
    const item = { label: t("Old keys", "Oude sleutels"), setup: "stale", status: "configured", env: stale.map((e) => e.name), models: [], slots: [] };
    const el = service(item);
    el.querySelector(".body > p").textContent = t("No service uses these keys any more. You can remove them.",
      "Geen dienst gebruikt deze sleutels nog. Je kunt ze verwijderen.");
    list.append(el);
    $("services").append(section);
  }
}

// The account section reuses the sign-in helpers from auth.js (passkey).
async function post(path, body = {}) {
  const response = await fetch("/" + path, {
    method: "POST", headers: { "Content-Type": "application/json", "X-Relay": "1" },
    body: JSON.stringify(body),
  });
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw Error(result.detail || "Request failed");
  return result;
}

function accountSection() {
  const section = node("section"), list = node("div", undefined, "list");
  section.append(node("h2", t("Account", "Account")), list);
  const el = node("details", undefined, "service"), id = "account";
  el.open = opened === id;
  el.ontoggle = () => {
    if (!el.open) { if (opened === id) opened = null; return; }
    opened = id;
    for (const other of document.querySelectorAll("details.service[open]")) if (other !== el) other.open = false;
  };
  const head = node("summary"), icon = node("span", "✓", "icon");
  icon.setAttribute("role", "img");
  icon.setAttribute("aria-label", t("Signed in", "Ingelogd"));
  const line = node("span", undefined, "line");
  line.append(node("strong", t("Account security", "Accountbeveiliging")), node("span", t("Passkeys and sign-out", "Passkeys en uitloggen"), "meta"));
  head.append(icon, line);
  const body = node("div", undefined, "body");
  body.append(node("p", t("Add a passkey within five minutes of signing in. Your authenticator still works. Other sessions will end.",
    "Voeg binnen vijf minuten na het inloggen een passkey toe. Je authenticator blijft werken. Andere sessies worden afgesloten.")));
  const result = node("p", undefined, "meta");
  result.setAttribute("role", "status");
  const links = node("div", undefined, "links");
  const add = node("button", t("Add a passkey", "Passkey toevoegen"));
  add.type = "button";
  add.onclick = async () => {
    add.disabled = true;
    result.textContent = "";
    try {
      await passkey(post, true);
      result.textContent = t("Passkey added.", "Passkey toegevoegd.");
    } catch (err) {
      result.textContent = err.message === "Sign out and sign in again to add a passkey."
        ? t(err.message, "Log uit en opnieuw in om een passkey toe te voegen.") : err.message;
    } finally {
      add.disabled = false;
    }
  };
  const out = node("button", t("Sign out", "Uitloggen"), "quiet");
  out.type = "button";
  out.onclick = async () => {
    await post("logout").catch(() => {});
    location.href = "/";
  };
  links.append(add, out);
  body.append(links, result);
  el.append(head, body);
  list.append(el);
  return section;
}

async function send(url, body) {
  const response = await fetch(url, {
    method: "POST", headers: { "Content-Type": "application/json", "X-Relay": "1" },
    body: JSON.stringify(body),
  });
  if (!response.ok) throw response;
  return response.json();
}

async function load(change, done) {
  if (busy) return;
  busy = true;
  $("actions").inert = $("services").inert = $("switch").disabled = true;
  $("notice").dataset.error = "false";
  $("notice").textContent = t("Loading…", "Laden…");
  try {
    if (change?.keys) {
      const result = await send("/api/keys", change.keys);
      // A new key: ask its provider right away which models it may use (best effort).
      if (change.keys.action === "add" && MODEL_KEYS.includes(change.keys.name))
        await send("/api/keys", { action: "models", name: change.keys.name, id: result.id }).catch(() => {});
    }
    if (change?.settings) await send("/api/settings", change.settings);
    if (!languageLoaded) {
      const saved = await fetch("/info", { cache: "no-store" })
        .then((r) => r.json()).then((info) => info?.studio?.ui).catch(() => null);
      if (saved) dutch = saved === "nl";
      languageLoaded = true;
    }
    const [settings, keyResponse] = await Promise.all([
      fetch("/api/settings", { cache: "no-store" }),
      fetch("/api/keys", { cache: "no-store" }),
    ]);
    if (!settings.ok) throw settings;
    data = await settings.json();
    keys = keyResponse.ok ? await keyResponse.json() : null;
    render();
    $("notice").textContent = done || (keys ? "" : t("Keys could not be read right now.", "Sleutels konden nu niet gelezen worden."));
  } catch (e) {
    $("notice").dataset.error = "true";
    if (e.status === 401) {
      data = null;
      render();
      $("notice").dataset.error = "false";
      $("notice").replaceChildren(node("a", t("Sign in to manage services", "Log in om diensten te beheren")));
      $("notice").firstChild.href = "/";
    } else if (e.status === 502) {
      $("notice").textContent = t("The provider did not return a model list. Check the key and try again.", "De dienst gaf geen modellenlijst. Controleer de sleutel en probeer opnieuw.");
    } else if (change?.keys?.action === "add" && e.status === 400) {
      $("notice").textContent = change.keys.name === "MUSE_MCP_SECRET"
        ? t("Not saved. The muse-mcp secret has at least 32 characters, without spaces.", "Niet opgeslagen. Het muse-mcp-geheim heeft minstens 32 tekens, zonder spaties.")
        : t("Not saved. Paste the key without spaces or line breaks.", "Niet opgeslagen. Plak de sleutel zonder spaties of regeleinden.");
    } else if (e.status === 413) {
      $("notice").textContent = t("Not saved. Too many keys stored; remove an old one first.", "Niet opgeslagen. Te veel sleutels; verwijder eerst een oude.");
    } else {
      $("notice").textContent = t("Not saved. Refresh and try again.", "Niet opgeslagen. Ververs en probeer opnieuw.");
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
  // Kept on the server, so every device opens in the same language.
  fetch("/studio", {
    method: "POST", headers: { "Content-Type": "application/json", "X-Relay": "1" },
    body: JSON.stringify({ ui: dutch ? "nl" : "en" }),
  }).catch(() => {});
  render();
  if (!data) load();
};
window.addEventListener("pageshow", (e) => { if (e.persisted) load(); });
render();
load();

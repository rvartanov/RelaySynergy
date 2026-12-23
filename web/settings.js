"use strict";

const $ = (id) => document.getElementById(id);
let languageLoaded = false;
const group = {
  chat: "agents", anthropic: "agents", mcp: "agents", audio: "speech", stt: "speech",
  tts: "speech", eleven: "speech", inbound: "access", identity: "access",
};
const TODO = ["missing", "key", "client", "authorize", "renew", "unverified"];
let data, keys, busy = false, opened = null, updated = "";
const shown = new Set();

function node(tag, label, cls) {
  const el = document.createElement(tag);
  if (label !== undefined) el.textContent = label;
  if (cls) el.className = cls;
  return el;
}

const two = (n) => String(n).padStart(2, "0");
const clock = (d) => `${two(d.getHours())}:${two(d.getMinutes())}`;
function when(seconds) {
  const d = new Date(seconds * 1000);
  return `${two(d.getDate())}-${two(d.getMonth() + 1)}-${d.getFullYear()} ${clock(d)}`;
}

function status(item) {
  return {
    missing: t("Setup needed"),
    configured: t("Ready"),
    unverified: t("Pairing not verified"),
    installed: t("Package installed"),
    device: window.speechSynthesis ? t("Browser supported") : t("Unavailable"),
    authorize: t("Sign in"),
    renew: t("Reconnect"),
    token: t("Signed in"),
    key: t("Key missing"),
    client: t("OAuth not enabled"),
  }[item.status];
}

function explanation(item) {
  const setup = {
    musemcp: t("Muse through the muse-mcp service on this server. Its secret is below."),
    muse: t("Install Muse Gadget SDK and pair on the server. Check pairing with musegadget doctor."),
    native: t("Requires a paired Python SDK, MUSE_VM_ID and voice admission from Muse."),
    apikey: t("Messages go to this service. Add its API key below; use is billed to that key, separate from any chat subscription."),
    hermes: t("Hermes also needs HERMES_URL on the server. Add a key below if it asks for one."),
    local: t("A server of your own with an OpenAI-compatible address, such as Ollama or LM Studio. Set LOCAL_AI_URL and LOCAL_AI_MODEL on the server. A key is optional."),
    audio: t("Transcription, voices and live conversations use the OpenAI API key. Pick the models below. Separate API billing applies."),
    whisper: t("Local recognition on this server. A larger model is more accurate but slower."),
    piper: t("Local speech with Piper. Voices installed: {count}. Pick the voice in the studio.", { count: item.count }),
    device: t("Playback uses a local voice for the selected language. Without a match, text only."),
    inbound: t("For trusted clients at /mcp/. Set MCP_TOKEN_SHA256 on the server and check the date in MCP_TOKEN_EXPIRES. Not an OAuth gateway."),
    oidc: t("Owner sign-in only, not API access. Register /callback and set OPENAI_CLIENT_ID and OWNER_EMAIL."),
  };
  if (item.setup !== "provider") return setup[item.setup];
  if (item.status === "client")
    return t("Sign-in with this service needs OAuth client details on the server.");
  if (item.oauth)
    return t("Sign in with this service. Signing out or a server restart clears the local token.");
  return {
    mcp: t("Outgoing MCP: one server-approved tool."),
    chat: t("Messages go to this service."),
    anthropic: t("Separate from your Claude.ai history."),
    stt: t("Speech to text · Receives audio."),
    tts: t("Text to speech · Receives replies."),
    eleven: t("ElevenLabs · Receives replies."),
  }[item.kind];
}

const keyTitles = {
  OPENAI_API_KEY: t("OpenAI voice"), OPENAI_CHAT_KEY: t("OpenAI agent (GPT)"), ANTHROPIC_API_KEY: "Anthropic (Claude)", GEMINI_API_KEY: "Google (Gemini)", XAI_API_KEY: "xAI (Grok)", OPENROUTER_API_KEY: "OpenRouter",
  ELEVENLABS_KEY: "ElevenLabs", LOCAL_AI_KEY: t("Local server"),
  HERMES_KEY: "Hermes", MUSE_MCP_SECRET: "muse-mcp",
};
const titleOf = (item) => item.title || (item.setup === "local" ? t("Local server") : item.label);
const keyName = (k, i) => k.label || t("Key {number}", { number: i + 1 });

function activeLabel(name) {
  const entry = keys?.names.find((e) => e.name === name);
  if (!entry || entry.blocked || !entry.active) return null;
  if (entry.active === "server") return t("server key");
  const i = entry.items.findIndex((k) => k.id === entry.active);
  return i < 0 ? null : keyName(entry.items[i], i);
}

function activeLevel(name) {
  const entry = keys?.names.find((e) => e.name === name);
  const level = entry?.items.find((k) => k.id === entry.active)?.models?.effort;
  return level && !entry.blocked ? levelNames()[level] : null;
}

function summaryLine(item) {
  const parts = [];
  if (item.model) parts.push(item.model);
  if (item.via && item.id === "pref:muse") parts.push(viaNames()[item.via.value]);
  for (const o of item.options || []) parts.push(valueNames()[o.value] || o.value);
  for (const name of item.env) {
    const level = activeLevel(name);
    if (level) parts.push(level);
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
    slot = select(t("Key name"));
    for (const k of item.slots) {
      const option = new Option(item.env[k.index] || String(k.index + 1), k.index, false, k.selected);
      if (!k.available) {
        option.disabled = true;
        option.text = t("{name} (no key yet)", { name: option.text });
      }
      slot.add(option);
    }
  }
  if (!model && !slot) return;
  const save = node("button", t("Save"));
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
      t("Saved. Earlier chat context for this service was cleared."));
  };
  form.append(save);
  box.append(form);
}

function reasonText(code) {
  return {
    "provider-no-oauth": t("This service offers no OAuth sign-in for API use."),
    "provider-no-mcp": t("This service has no MCP connection for chat."),
    "provider-no-api": t("Muse has no public API."),
    "provider-fixed": t("Set on the server; another way needs a new route there."),
    "muse-mcp-missing": t("muse-mcp is not set up on the server."),
    "muse-sdk-missing": t("Muse Gadget SDK is not installed on the server."),
    "not-downloaded": t("Not downloaded yet."),
    "downloading": t("Downloading… refresh in a minute."),
    "download-failed": t("Download failed. Try again."),
  }[code] || code;
}

const viaNames = () => ({
  api: t("API key"), oauth: "OAuth", mcp: "MCP", sdk: t("Local SDK"),
});
const fieldNames = () => ({
  model: t("Model size"), stt_model: t("Speech to text"),
  tts_model: t("Text to speech"), realtime_model: t("Live (Realtime)"),
  speed: t("Speaking pace"), chat: t("Chat"),
});
const levelNames = () => ({
  off: t("Off"), low: t("Low"), medium: t("Medium"), high: t("High"),
  xhigh: t("Extra high"), max: t("Maximum"),
});
const valueNames = () => ({
  slow: t("Slow"), normal: t("Normal"), fast: t("Fast"),
});
const speedHints = () => ({
  fastest: t("fastest"), fast: t("fast"), balanced: t("balanced"),
  slow: t("slow, more accurate"), slowest: t("slowest, most accurate"),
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
    if (c.value === current) label.append(node("span", t("Active"), "tag"));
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
    box.append(node("p", t("Connection") + " · " + names[item.via.value], "meta"));
    return;
  }
  const pick = item.id === "pref:muse"
    ? (value) => load({ settings: { id: item.id, field: "via", value } },
      t("Connection changed."))
    : null;
  box.append(radios(item, t("Connection"), choices, item.via.value, pick));
}

function optionBlocks(item, box) {
  const names = fieldNames(), values = valueNames(), hints = speedHints();
  for (const o of item.options || []) {
    const choices = o.choices.map((c) => ({
      ...c,
      label: c.hint?.size === "server" ? `${c.value} · ${t("set on the server")}`
        : c.hint ? `${c.value} · ${c.hint.size} · ${hints[c.hint.speed] || c.hint.speed}` : values[c.value] || c.value,
    }));
    const extra = item.download && o.field === "model"
      ? (c, row) => {
        if (c.available || c.reason === "downloading" || data.demo) return;
        const get = node("button", t("Download"), "quiet");
        get.type = "button";
        get.setAttribute("aria-label", t("Download {model}", { model: c.value }));
        get.onclick = () => load({ settings: { id: item.id, action: "download", value: c.value } },
          t("Download started. Refresh in a minute."));
        row.append(get);
      }
      : null;
    box.append(radios(item, names[o.field] || o.field, choices, o.value,
      (value) => load({ settings: { id: item.id, field: o.field, value } }, t("Saved.")), extra));
  }
}

const MODEL_KEYS = ["ANTHROPIC_API_KEY", "OPENAI_CHAT_KEY", "GEMINI_API_KEY", "XAI_API_KEY", "OPENROUTER_API_KEY", "OPENAI_API_KEY"];

// Each key carries its own model choices; switching the active key switches them too.
function keyModels(name, k, box) {
  const fields = Object.keys(k.models || {});
  if (!fields.length) return;
  const names = { ...fieldNames(), model: "Model", effort: t("Thinking level") };
  const form = node("div", undefined, "choices models");
  for (const field of fields) {
    const label = node("label", names[field] || field), select = node("select");
    const effort = field === "effort", list = k.catalog?.[field] || [];
    const offered = effort ? k.levels
      : [...new Set([k.models[field], k.defaults?.[field], ...list].filter(Boolean))];
    for (const m of offered) {
      const gone = !effort && m === k.models[field] && m !== k.defaults?.[field] && list.length && !list.includes(m);
      const text = effort ? levelNames()[m] : gone ? t("{model} · not in the list any more", { model: m }) : m;
      select.add(new Option(text, m, false, m === k.models[field]));
    }
    select.disabled = keys.demo || !k.readable;
    select.onchange = () => load({ keys: { action: "model", name, id: k.id, field, model: select.value } },
      effort ? t("Thinking level saved for this key.") : t("Model saved for this key."));
    label.append(select);
    form.append(label);
  }
  if (!keys.demo && k.readable) {
    const refresh = node("button", t("Refresh model list"), "quiet");
    refresh.type = "button";
    refresh.onclick = () => load({ keys: { action: "models", name, id: k.id } },
      t("Model list updated."));
    form.append(refresh);
  }
  box.append(form);
  if (k.fetched) box.append(node("p", t("Models fetched {date}", { date: when(k.fetched) }), "meta"));
}

function accountLogin() {
  const box = node("div", undefined, "links");
  const link = node("button", t("Sign in with OpenRouter"), "connect");
  const problem = node("span", t("OpenRouter then makes a key for this app."), "meta");
  link.type = "button";
  problem.setAttribute("role", "status");
  link.onclick = async () => {
    link.disabled = true;
    try {
      location.href = (await post("connect/openrouter")).url;
    } catch (e) {
      link.disabled = false;
      problem.textContent = e.status === 409
        ? t("Too many keys stored; remove an old one first.")
        : t("Connecting did not start. Refresh the page and try again.");
    }
  };
  box.append(link, problem);
  return box;
}

function keyBlock(name, item, box) {
  const entry = keys?.names.find((e) => e.name === name);
  if (!entry) return;
  const set = node("fieldset", undefined, "keys");
  set.append(node("legend", (keyTitles[name] || name) + " · " + t("keys")));
  const users = data.services.filter((s) => s !== item && s.env.includes(name)).map(titleOf);
  if (users.length) set.append(node("p", t("Also used by: {names}", { names: users.join(", ") }), "meta"));
  if (entry.blocked)
    set.append(node("p", t("The active key cannot be read. Pick another one or add it again."), "warn"));
  const radio = (id, disabled) => {
    const input = node("input");
    input.type = "radio";
    input.name = "active-" + itemId(item) + "-" + name;
    input.value = id;
    input.checked = entry.active === id;
    input.disabled = disabled || keys.demo;
    input.onchange = () => load({ keys: { action: "select", name, id } },
      t("Active key changed. Earlier chat context was cleared."));
    return input;
  };
  entry.items.forEach((k, i) => {
    const row = node("div", undefined, "key"), pick = node("label", undefined, "pick");
    const name_ = node("span", keyName(k, i));
    if (entry.active === k.id && !entry.blocked) name_.append(node("span", t("Active"), "tag"));
    pick.append(radio(k.id, !k.readable), name_);
    const value = node("code", undefined, "value");
    if (!k.readable) value.textContent = t("Unreadable, add it again");
    else if (k.value === null) value.textContent = "•".repeat(8);
    else value.textContent = shown.has(k.id) ? k.value : "•".repeat(8) + k.value.slice(-4);
    row.append(pick, value);
    if (k.at) row.append(node("span", t("Added {date}", { date: when(k.at) }), "meta"));
    if (!keys.demo) {
      const tools = node("span", undefined, "row-actions");
      if (k.readable && k.value !== null) {
        const show = node("button", shown.has(k.id) ? t("Hide") : t("Show"), "quiet");
        show.type = "button";
        show.setAttribute("aria-label", t(shown.has(k.id) ? "Hide {key}" : "Show {key}", { key: keyName(k, i) }));
        show.onclick = () => {
          // Update in place: never re-render, so typed fields elsewhere keep their text.
          const open = !shown.has(k.id);
          open ? shown.add(k.id) : shown.delete(k.id);
          value.textContent = open ? k.value : "•".repeat(8) + k.value.slice(-4);
          show.textContent = open ? t("Hide") : t("Show");
          show.setAttribute("aria-label", t(open ? "Hide {key}" : "Show {key}", { key: keyName(k, i) }));
        };
        tools.append(show);
      }
      const remove = node("button", t("Remove"), "quiet");
      remove.type = "button";
      remove.setAttribute("aria-label", t("Remove {key}", { key: keyName(k, i) }));
      remove.onclick = () => {
        if (confirm(t('Remove "{name}"? It cannot be restored.', { name: keyName(k, i) })))
          load({ keys: { action: "remove", name, id: k.id } }, t("Key removed."));
      };
      tools.append(remove);
      row.append(tools);
    }
    set.append(row);
    keyModels(name, k, set);
  });
  if (entry.server) {
    const row = node("div", undefined, "key"), pick = node("label", undefined, "pick");
    const label = node("span", t("Set on the server"));
    if (entry.active === "server") label.append(node("span", t("Active"), "tag"));
    pick.append(radio("server", false), label);
    row.append(pick);
    set.append(row);
  }
  if (!entry.items.length && !entry.server) set.append(node("p", t("No key yet."), "meta"));
  if (!keys.demo && !entry.stale) {
    const form = node("form", undefined, "choices add");
    const labelBox = node("label", t("Name (optional)")), label = node("input");
    label.maxLength = 60;
    label.autocomplete = "off";
    label.placeholder = t("e.g. Work");
    labelBox.append(label);
    const valueBox = node("label", t("Key")), value = node("input");
    value.autocomplete = "off";
    value.spellcheck = false;
    value.maxLength = 4096;
    value.required = true;
    valueBox.append(value);
    const save = node("button", t("Add"));
    form.append(labelBox, valueBox, save);
    if (entry.account) set.append(accountLogin());
    form.onsubmit = (e) => {
      e.preventDefault();
      const body = { action: "add", name, label: label.value.trim(), value: value.value.trim() };
      if (!body.value) return;
      load({ keys: body }, t("Key added and active."));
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
  text.append(node("strong", titleOf(item)));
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
    const link = node("button", item.forget ? t("Sign in again") : t("Sign in (OAuth)"), "connect");
    link.type = "button";
    link.onclick = async () => {
      link.disabled = true;
      try {
        location.href = (await post("connect/" + item.oauth)).url;
      } catch {
        link.disabled = false;
        problem.textContent = t("Connecting did not start. Refresh the page and try again.");
      }
    };
    const problem = node("span", undefined, "meta");
    problem.setAttribute("role", "status");
    links.append(link);
    if (item.forget) {
      const forget = node("button", t("Sign out here"), "quiet");
      forget.type = "button";
      forget.onclick = () => {
        if (confirm(t("Forget the token for all sessions? Access at the service is not revoked.")))
          load({ settings: { id: item.id, action: "forget" } }, t("Signed out."));
      };
      links.append(forget);
    }
    body.append(links, problem);
  } else if (item.setup === "provider" && item.status === "client") {
    const off = node("button", t("Sign in (OAuth)"));
    off.disabled = true;
    off.title = explanation(item);
    body.append(off);
  }
  el.append(body);
  return el;
}

function render() {
  document.documentElement.lang = i18n.lang;
  $("title").textContent = t("Services");
  document.title = $("title").textContent + " · RelaySynergy";
  $("switch").value = i18n.choice;
  $("switch").setAttribute("aria-label", t("Language (Auto follows your device)"));
  $("switch").options[0].textContent = t("Auto");
  $("subtitle").textContent = t("Each service with its keys, sign-in and model. Keys are stored encrypted on this server.");
  $("refresh").textContent = t("Updated {time} · Refresh", { time: updated });
  $("footer").textContent = t("New services and MCP tools are added on the server. Changes apply from the next request.");
  $("part-of").textContent = t("Part of MegaVibe");
  $("actions").hidden = !data;
  $("services").replaceChildren();
  $("demo").hidden = !data?.demo;
  $("demo").textContent = t("Demo · Read-only. External services are disabled.");
  if (!data) return;
  const titles = {
    agents: t("AI providers"),
    speech: t("Voices"),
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
    section.append(node("h2", t("Keys no longer used")), list);
    const item = { label: t("Old keys"), setup: "stale", status: "configured", env: stale.map((e) => e.name), models: [], slots: [] };
    const el = service(item);
    el.querySelector(".body > p").textContent = t("No service uses these keys any more. You can remove them.");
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
  section.append(node("h2", t("Account")), list);
  const el = node("details", undefined, "service"), id = "account";
  el.open = opened === id;
  el.ontoggle = () => {
    if (!el.open) { if (opened === id) opened = null; return; }
    opened = id;
    for (const other of document.querySelectorAll("details.service[open]")) if (other !== el) other.open = false;
  };
  const head = node("summary"), icon = node("span", "✓", "icon");
  icon.setAttribute("role", "img");
  icon.setAttribute("aria-label", t("Signed in"));
  const line = node("span", undefined, "line");
  line.append(node("strong", t("Account security")), node("span", t("Passkeys and sign-out"), "meta"));
  head.append(icon, line);
  const body = node("div", undefined, "body");
  body.append(node("p", t("Adding a passkey takes a new code from your authenticator, which keeps working. Other sessions will end.")));
  const result = node("p", undefined, "meta");
  result.setAttribute("role", "status");
  const links = node("div", undefined, "links");
  const form = node("form", undefined, "add"), label = node("label", t("Authenticator code")), code = node("input");
  code.id = label.htmlFor = "passkey-code";
  code.inputMode = "numeric";
  code.autocomplete = "one-time-code";
  code.pattern = "[0-9]{6}";
  code.maxLength = 6;
  code.required = true;
  const add = node("button", t("Add a passkey"));
  form.append(label, code, add);
  form.onsubmit = async (e) => {
    e.preventDefault();
    add.disabled = true;
    result.textContent = "";
    try {
      await passkey(post, true, code.value);
      result.textContent = t("Passkey added.");
    } catch (err) {
      result.textContent = t(err.message);
    } finally {
      code.value = "";
      add.disabled = false;
    }
  };
  const out = node("button", t("Sign out"), "quiet");
  out.type = "button";
  out.onclick = async () => {
    await post("logout").catch(() => {});
    location.href = "/";
  };
  links.append(out);
  body.append(form, result, links);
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

// Best effort: without an answer the earlier list stays.
const asked = new Set();
function fetchList(name, id) {
  asked.add(id);
  return send("/api/keys", { action: "models", name, id }).then(() => true, () => false);
}

// Model lists older than twelve hours are fetched again, once per visit and in the background.
async function freshen() {
  if (!keys || keys.demo) return;
  const due = keys.names.flatMap((e) => e.items
    .filter((k) => k.id === e.active && k.old && k.readable && !asked.has(k.id))
    .map((k) => fetchList(e.name, k.id)));
  if (!(await Promise.all(due)).some(Boolean) || busy) return;
  const response = await fetch("/api/keys", { cache: "no-store" }).catch(() => null);
  // Never redraw a card that someone is working in; the next refresh shows the new list.
  if (!response?.ok || busy || document.querySelector("#services details[open]")) return;
  keys = await response.json();
  if (!busy && !document.querySelector("#services details[open]")) render();
}

async function load(change, done) {
  if (busy) return;
  busy = true;
  $("actions").inert = $("services").inert = $("switch").disabled = true;
  $("notice").dataset.error = "false";
  $("notice").textContent = t("Loading…");
  try {
    if (change?.keys) {
      const result = await send("/api/keys", change.keys);
      // A new key: ask its provider right away which models it may use (best effort).
      if (change.keys.action === "add" && MODEL_KEYS.includes(change.keys.name))
        await fetchList(change.keys.name, result.id);
      // Another key: its own model list belongs with it.
      const next = change.keys.action === "select" && keys?.names.find((e) => e.name === change.keys.name)
        ?.items.find((k) => k.id === change.keys.id);
      if (next?.old && next.readable) await fetchList(change.keys.name, next.id);
    }
    if (change?.settings) await send("/api/settings", change.settings);
    if (!languageLoaded) {
      const saved = await fetch("/info", { cache: "no-store" })
        .then((r) => r.json()).then((info) => info?.studio?.ui).catch(() => null);
      i18n.choice = saved;
      languageLoaded = true;
    }
    const [settings, keyResponse] = await Promise.all([
      fetch("/api/settings", { cache: "no-store" }),
      fetch("/api/keys", { cache: "no-store" }),
    ]);
    if (!settings.ok) throw settings;
    data = await settings.json();
    keys = keyResponse.ok ? await keyResponse.json() : null;
    updated = clock(new Date());
    render();
    freshen();
    $("notice").textContent = done || (keys ? "" : t("Keys could not be read right now."));
  } catch (e) {
    $("notice").dataset.error = "true";
    if (e.status === 401) {
      data = null;
      render();
      $("notice").dataset.error = "false";
      $("notice").replaceChildren(node("a", t("Sign in to manage services")));
      $("notice").firstChild.href = "/";
    } else if (e.status === 502) {
      $("notice").textContent = t("The provider did not return a model list. Check the key and try again.");
    } else if (change?.keys?.action === "add" && e.status === 400) {
      $("notice").textContent = change.keys.name === "MUSE_MCP_SECRET"
        ? t("Not saved. The muse-mcp secret has at least 32 characters, without spaces.")
        : t("Not saved. Paste the key without spaces or line breaks.");
    } else if (e.status === 413) {
      $("notice").textContent = t("Not saved. Too many keys stored; remove an old one first.");
    } else {
      $("notice").textContent = t("Not saved. Refresh and try again.");
      $("actions").hidden = false;
    }
  } finally {
    busy = false;
    $("actions").inert = $("services").inert = $("switch").disabled = false;
  }
}
$("refresh").onclick = () => load();
$("switch").onchange = () => {
  i18n.choice = $("switch").value;
  // Kept on the server, so every device opens in the same language.
  fetch("/studio", {
    method: "POST", headers: { "Content-Type": "application/json", "X-Relay": "1" },
    body: JSON.stringify({ ui: i18n.choice }),
  }).catch(() => {});
  render();
  if (!data) load();
};
window.addEventListener("pageshow", (e) => { if (e.persisted) load(); });
i18n.ready.then(() => {
  render();
  // Back from signing in with an OpenRouter account.
  const result = location.hash;
  if (result.startsWith("#openrouter-")) history.replaceState(null, "", location.pathname);
  load().then(() => {
    const entry = keys?.names.find((e) => e.account);
    const key = entry?.items.find((k) => k.id === entry.active);
    // Anyone can make a link with this ending, so the key itself has to be there.
    if (result === "#openrouter-ok" && key && Math.abs(Date.now() / 1000 - key.at) < 300)
      $("notice").textContent = t("Signed in with OpenRouter. The new key is active.");
    if (result === "#openrouter-failed" && data)
      $("notice").textContent = t("Signing in with OpenRouter did not finish. Try again or add a key.");
  });
});

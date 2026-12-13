const $ = (id) => document.getElementById(id);
const agent = $("agent"),
  stt = $("stt"),
  tts = $("tts"),
  mode = $("mode"),
  lang = $("lang"),
  voice = $("voice"),
  call = $("call"),
  log = $("log"),
  synth = window.speechSynthesis;
let info,
  current,
  level = 0;
const words = {
  "Voice studio": "Spraakstudio",
  "AI provider": "AI-aanbieder",
  Conversation: "Gespreksmodus",
  Chained: "In stappen",
  "Live conversation with OpenAI Realtime; the AI provider choice is not used. API charges apply.": "Live gesprek met OpenAI Realtime; de gekozen AI-aanbieder wordt niet gebruikt. Er gelden API-kosten.",
  "Speech to text": "Spraak naar tekst",
  "Text to speech": "Tekst naar spraak",
  Language: "Taal",
  Voice: "Stem",
  "Start call": "Gesprek starten",
  "End call": "Gesprek stoppen",
  "Call closed": "Gesprek beëindigd",
  "Skip audio": "Audio overslaan",
  "Clear local chat": "Lokale chat wissen",
  "Local history cleared": "Lokale chat gewist",
  "Type a message": "Typ een bericht",
  "Text only": "Alleen tekst",
  Send: "Versturen",
  You: "Jij",
  Listening: "Luisteren",
  Sending: "Versturen",
  Ready: "Klaar",
  Connecting: "Verbinden",
  "Waiting for reply": "Wachten op antwoord",
  "Network too slow": "Netwerk te traag",
  "Choices not saved": "Keuzes niet opgeslagen",
  "Use HTTPS or localhost for microphone access.": "Gebruik HTTPS of localhost voor de microfoon.",
  "Select Muse, pair the SDK and set MUSE_VM_ID.": "Kies Muse, koppel de SDK en stel MUSE_VM_ID in.",
  "OpenAI Realtime needs an API key and demo disabled.": "OpenAI Realtime vereist een API-sleutel en werkt niet in de demo.",
  "Install faster-whisper on the server.": "Installeer faster-whisper op de server.",
  "Direct Muse audio. May replace an active call.": "Rechtstreeks met Muse. Dit kan een actief gesprek vervangen.",
  "OpenAI relays audio and may rephrase messages. API charges apply.": "OpenAI verwerkt de audio en kan berichten herformuleren. Er gelden API-kosten.",
};
const tr = (t) => useDutch ? words[t] || t : t;
const state = (t) => ($("state").textContent = tr(t));

function translateRoom() {
  if (!useDutch) return;
  for (const el of document.querySelectorAll("#room h1, #room label, #room button, #room option, #state")) {
    if (el.firstChild?.nodeType === Node.TEXT_NODE)
      el.firstChild.textContent = tr(el.firstChild.textContent.trim());
  }
  $("text").placeholder = tr($("text").placeholder);
  document.querySelector("#room footer").textContent =
    "AI-stemmen · Berichten kunnen je agent acties laten uitvoeren.";
}
function line(who, text) {
  const p = document.createElement("p"),
    b = document.createElement("b");
  b.textContent = who;
  p.append(b, document.createTextNode(text));
  log.append(p);
  log.scrollTop = log.scrollHeight;
}
async function post(path, data = {}) {
  const r = await fetch("/" + path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Relay": "1" },
    body: JSON.stringify(data),
  });
  if (r.status === 401) location.reload();
  const obj = await r.json();
  if (!r.ok) throw Error(obj.detail || "Request failed");
  return obj;
}
$("exit").onclick = async () => {
  stop();
  await post("logout");
  location.reload();
};
$("chat").onsubmit = async (e) => {
  e.preventDefault();
  const input = $("text"),
    text = input.value.trim();
  if (!text || input.disabled) return;
  input.disabled = agent.disabled = call.disabled = true;
  input.value = "";
  line(tr("You"), text);
  state("Waiting for reply");
  try {
    line(agent.value, (await post("ask", { text, agent: agent.value })).reply);
    state("Ready");
  } catch (err) {
    state(err.message);
  } finally {
    input.disabled = agent.disabled = false;
    preferences();
    input.focus();
  }
};
function preferences() {
  const m = mode.value,
    native = m === "native",
    chain = m === "chain",
    device = chain && tts.value === "Device";
  $("prefs").hidden = native;
  $("speech").hidden = !chain;
  const old = voice.value;
  voice.replaceChildren();
  if (device) {
    for (const v of synth?.getVoices() || [])
      if (v.localService && v.lang.toLowerCase().startsWith(lang.value))
        voice.add(new Option(v.name, v.voiceURI));
    if (!voice.length) voice.add(new Option(tr("Text only"), ""));
  } else
    for (const v of chain ? info.outputs[tts.value] : info.voices)
      voice.add(new Option(v, v));
  if ([...voice.options].some((o) => o.value === old)) voice.value = old;
  let reason = "";
  if (native && (!info.native || agent.value !== "Muse"))
    reason = "Select Muse, pair the SDK and set MUSE_VM_ID.";
  if ((m === "live" || m === "direct") && !info.cloud)
    reason = "OpenAI Realtime needs an API key and demo disabled.";
  if (chain && stt.value === "Whisper" && !info.local)
    reason = "Install faster-whisper on the server.";
  call.disabled = !!reason;
  $("note").textContent =
    tr(reason) ||
    (native
      ? tr("Direct Muse audio. May replace an active call.")
      : chain
        ? useDutch
          ? "Pauzeer om te versturen. Spraak gaat naar " + stt.value + ", antwoorden naar " + tts.value + "."
          : "Pause to send. Speech goes to " + stt.value + " and replies to " + tts.value + "."
        : m === "direct"
          ? tr("Live conversation with OpenAI Realtime; the AI provider choice is not used. API charges apply.")
          : tr("OpenAI relays audio and may rephrase messages. API charges apply."));
}
$("clear").onclick = async () => {
  try {
    await post("clear", { agent: agent.value });
    log.replaceChildren();
    state("Local history cleared");
  } catch (e) {
    state(e.message);
  }
};
async function init() {
  info = await (await fetch("/info")).json();
  if (!info.ok) {
    showLogin(info, post);
    return;
  }
  showAccount(post);
  translateRoom();
  $("room").hidden = $("exit").hidden = false;
  $("badge").textContent = info.demo
    ? useDutch ? "DEMO / ALLEEN ECHO" : "DEMO / ECHO ONLY"
    : useDutch ? "PERSOONLIJK / SPRAAK" : "PERSONAL / VOICE";
  const names = new Intl.DisplayNames([useDutch ? "nl" : "en"], { type: "language" });
  for (const code of info.languages) lang.add(new Option(names.of(code), code));
  for (const [select, values] of [
    [agent, info.agents],
    [stt, info.inputs],
    [tts, Object.keys(info.outputs)],
  ])
    for (const v of values) select.add(new Option(v, v));
  for (const [id, name] of Object.entries(info.connections)) {
    const a = document.createElement("a");
    a.href = "/connect/" + id;
    a.textContent = useDutch ? name + " koppelen" : "Connect " + name;
    $("connections").append(a);
  }
  agent.onchange = () => {
    log.replaceChildren();
    state("Ready");
    preferences();
  };
  mode.onchange = lang.onchange = stt.onchange = tts.onchange = preferences;
  synth?.addEventListener("voiceschanged", () => {
    if (!current) {
      preferences();
      pickSaved(voice, "voice");
    }
  });
  // Choices live on the server, so phone and desktop start the same way.
  for (const [el, k] of [[agent, "agent"], [mode, "mode"], [stt, "stt"], [tts, "tts"], [lang, "lang"]])
    pickSaved(el, k);
  preferences();
  pickSaved(voice, "voice");
  for (const el of [agent, mode, stt, tts, lang, voice]) el.addEventListener("change", remember);
}
function pickSaved(el, k) {
  const v = info.studio?.[k];
  if (v !== undefined && [...el.options].some((o) => o.value === v)) el.value = v;
}
function remember() {
  const choices = { agent: agent.value, mode: mode.value, stt: stt.value, tts: tts.value, lang: lang.value, voice: voice.value };
  info.studio = { ...info.studio, ...choices };
  post("studio", choices).catch(() => state("Choices not saved"));
}
function flush(s) {
  for (const src of s.sources) src.stop();
  s.sources.clear();
  s.next = 0;
  synth?.cancel();
}
function stop(message = "Ready") {
  const s = current;
  current = null;
  if (s) {
    flush(s);
    s.sock?.close();
    s.stream?.getTracks().forEach((t) => t.stop());
    s.ctx.close();
  }
  for (const el of [agent, mode, stt, tts, lang, voice, $("text"), $("clear")])
    el.disabled = false;
  call.textContent = tr("Start call");
  call.className = "";
  $("skip").hidden = true;
  level = 0;
  state(message);
}
function play(s, buf) {
  const samples = new Int16Array(buf),
    audio = s.ctx.createBuffer(1, samples.length, 24000);
  const data = audio.getChannelData(0);
  for (let i = 0; i < samples.length; i++) data[i] = samples[i] / 32768;
  const src = s.ctx.createBufferSource();
  src.buffer = audio;
  src.connect(s.ctx.destination);
  s.sources.add(src);
  src.onended = () => s.sources.delete(src);
  const start = Math.max(s.ctx.currentTime, s.next);
  s.next = start + audio.duration;
  src.start(start);
}
function listen(s) {
  if (current !== s) return;
  if (s.sources.size || synth?.speaking || synth?.pending)
    return setTimeout(() => listen(s), 80);
  s.busy = false;
  s.skip = false;
  state("Listening");
}
function capture(s, a) {
  if (!s.ready || s.busy || s.sock.readyState !== 1) return;
  let power = 0;
  for (const x of a) power += x * x;
  level = Math.sqrt(power / a.length) / 32768;
  if (s.sock.bufferedAmount > 240000) return stop("Network too slow");
  if (s.live) return s.sock.send(a);
  s.frames.push(a);
  if (level > 0.015) {
    s.talking = true;
    s.quiet = 0;
  } else s.quiet++;
  if (!s.talking && s.frames.length > 6) s.frames.shift();
  if (s.talking && (s.quiet >= 18 || s.frames.length >= 1100)) {
    const turn = new Int16Array(960 * s.frames.length);
    s.frames.forEach((f, i) => turn.set(f, 960 * i));
    s.sock.send(turn);
    s.busy = true;
    s.frames = [];
    s.quiet = 0;
    s.talking = false;
    level = 0;
    state("Sending");
  }
}
async function start() {
  if (current) return stop();
  if (!navigator.mediaDevices)
    return state("Use HTTPS or localhost for microphone access.");
  const s = (current = {
    ctx: new AudioContext(),
    sources: new Set(),
    next: 0,
    frames: [],
    quiet: 0,
    live: ["native", "live", "direct"].includes(mode.value),
  });
  call.className = "on";
  call.textContent = tr("End call");
  $("skip").hidden = s.live;
  for (const el of [agent, mode, stt, tts, lang, voice, $("text"), $("clear")])
    el.disabled = true;
  state("Connecting");
  try {
    await s.ctx.resume();
    await s.ctx.audioWorklet.addModule("/pcm.js");
    s.stream = await navigator.mediaDevices.getUserMedia({
      audio: {
        echoCancellation: true,
        noiseSuppression: true,
        channelCount: 1,
      },
    });
    if (s !== current) return s.stream.getTracks().forEach((t) => t.stop());
    const cap = new AudioWorkletNode(s.ctx, "capture");
    s.ctx.createMediaStreamSource(s.stream).connect(cap);
    cap.connect(s.ctx.destination);
    cap.port.onmessage = (e) => {
      if (current === s) capture(s, e.data);
    };
    const sock = (s.sock = new WebSocket(
      (location.protocol === "https:" ? "wss://" : "ws://") +
        location.host +
        "/audio",
    ));
    sock.binaryType = "arraybuffer";
    sock.onopen = () =>
      sock.send(
        JSON.stringify({
          mode: mode.value,
          lang: lang.value,
          voice: voice.value,
          agent: agent.value,
          stt: stt.value,
          tts: tts.value,
        }),
      );
    sock.onclose = () => {
      if (current === s) stop("Call closed");
    };
    sock.onmessage = (e) => {
      if (current !== s) return;
      if (typeof e.data !== "string") {
        if (!s.skip) play(s, e.data);
        return;
      }
      const msg = JSON.parse(e.data);
      if (msg.error) return stop(msg.error);
      if (msg.ready) {
        s.ready = true;
        state("Listening");
      }
      if (msg.flush) flush(s);
      if (msg.you) line(tr("You"), msg.you);
      if (msg.muse) line(mode.value === "direct" ? "OpenAI" : agent.value, msg.muse);
      if (msg.state) state(msg.state);
      if (msg.speak && !s.skip && voice.value) {
        const u = new SpeechSynthesisUtterance(msg.speak);
        const v = synth
          .getVoices()
          .find((v) => v.voiceURI === voice.value && v.localService);
        if (v) {
          u.voice = v;
          u.lang = v.lang;
          synth.speak(u);
        }
      }
      if (msg.done) listen(s);
    };
  } catch (err) {
    if (current === s) stop(err.message);
  }
}
call.onclick = start;
$("skip").onclick = () => {
  if (current?.busy) {
    current.skip = true;
    flush(current);
  }
};
window.addEventListener("pagehide", () => stop());
const pen = document.querySelector("canvas").getContext("2d");
function draw(t) {
  pen.clearRect(0, 0, 170, 90);
  pen.fillStyle = "#87ffdf";
  for (let i = 0; i < 25; i++) {
    const h =
      4 +
      Math.sin((i * Math.PI) / 24) ** 2 *
        (18 + Math.min(50, level * 550)) *
        (1 + 0.7 * Math.sin(i * 1.7 + (current ? t / 140 : 0)));
    pen.fillRect(11 + i * 6, 45 - h / 2, 3, h);
  }
  requestAnimationFrame(draw);
}
draw(0);
init();

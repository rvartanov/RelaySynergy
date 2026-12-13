# Connections / Koppelingen

## English

Sign in as the owner. Open **Settings** (`/settings.html`) and filter by AI agents, speech & voices or MCP & sign-in. The language switch changes only this page. Refresh rereads the running process, not the configuration file. **Configured** means that the local prerequisites were found. No messages, test audio or paid requests are sent by the inventory. In demo mode the page is read-only and external services are disabled.

1. **Connect** starts the provider’s configured OAuth flow. Check the provider and requested permissions. After authorization return to Settings. “OAuth token present” does not guarantee validity or service availability. Reconnect after expiry, sign-out or a server restart. **Disconnect locally** forgets the in-memory token across sessions; revoke upstream access at the provider. ChatGPT owner sign-in does not provide API access.
2. **Apply** selects a pre-approved model and/or server key for an existing provider. Finish ongoing calls first. Changes affect subsequent requests in the running process, including other tabs and HTTP MCP. A switch or local disconnect clears that provider’s in-memory conversation context across channels. It does not erase the provider’s records. Restart an independent stdio process to pick up saved choices.
3. **Keys**: enter an API key (OpenAI, Anthropic, ElevenLabs, Hermes, the muse-mcp secret, or a key name that a provider route uses) with a fresh code from your authenticator app. The key is stored AES-GCM encrypted with the private auth key in STATE_DIR/keys.json, bound to its name, never shown again, and takes effect at once. A key saved here wins over the same name in the server environment; **Remove from app** falls back to the server value, if any. Every save or removal is logged by name only. If the auth key is replaced, stored keys can no longer be read: they are switched off (no fallback to the server value) and shown as unreadable until you enter them again or remove them.
4. **Server setup**: the operator pairs Muse with its SDK and checks `musegadget doctor`; no pairing codes go into this page. For GPT, Claude, Hermes, local Whisper/Piper and incoming MCP, follow the server prerequisites on each card. OpenAI audio uses OPENAI_API_KEY independently from chat. Choose the active agent, speech engines and voice in the studio.

Operator: use the private file indicated by RELAY_PROVIDER_CONFIG (otherwise providers.json beside the app), then restart. Add outgoing MCP tools and OAuth destinations only there. See providers.example.json for registration examples. Below, **Default** and **Key 2** mean the original key reference and the first extra reference. Never put secrets in names, models or this file. Supply values under Keys or in the private service environment. Do not mix provider key selection with OAuth.

```json
{
  "Example": {
    "kind": "chat",
    "url": "https://agent.example.org/v1/chat/completions",
    "model": "default-model",
    "settings_models": ["other-model"],
    "key": "EXAMPLE_PRIMARY",
    "settings_keys": ["EXAMPLE_SECONDARY"]
  }
}
```

Private, non-secret selections are stored atomically in STATE_DIR/settings.json (0600; directory 0700). Run a single application worker. A changed provider definition invalidates its old overrides. Back up the state directory before an upgrade. No live credentials are needed to run `python -m unittest test_settings`.

## Nederlands

Log in als eigenaar. Open **Settings** (`/settings.html`) en filter op AI-agents, spraak en stemmen of MCP en inloggen. De taalkeuze geldt alleen voor deze pagina. Verversen leest de actieve instellingen, niet opnieuw het configuratiebestand. **Ingesteld** betekent dat de lokale vereisten gevonden zijn. De controle stuurt geen berichten, testaudio of betaalde verzoeken. In demomodus is het scherm alleen-lezen en zijn externe diensten uitgeschakeld.

1. **Koppelen** opent de vooraf ingestelde OAuth-aanmelding. Controleer de dienst en gevraagde rechten. Ga na toestemming terug naar de instellingen. “OAuth-token aanwezig” garandeert geen toegang of bereikbaarheid. Koppel opnieuw na verlopen, uitloggen of een herstart. **Lokaal loskoppelen** vergeet het token voor alle sessies. Trek de rechten bij de dienst zelf in. Inloggen als eigenaar met ChatGPT geeft geen API-toegang.
2. **Toepassen** kiest een vooraf toegestaan model of een serversleutel. Beëindig eerst lopende gesprekken. De wijziging geldt vanaf het volgende verzoek in dit proces, ook in andere tabbladen en via HTTP-MCP. Wisselen of lokaal loskoppelen wist de lokale gesprekscontext van deze dienst op alle kanalen, niet de gegevens bij de aanbieder. Herstart een afzonderlijk stdio-proces om de keuzes over te nemen.
3. **Sleutels**: vul een API-sleutel in (OpenAI, Anthropic, ElevenLabs, Hermes, het muse-mcp-geheim, of een sleutelnaam die een dienstroute gebruikt) met een nieuwe code uit je authenticator-app. De sleutel wordt AES-GCM-versleuteld met de privé auth-sleutel bewaard in STATE_DIR/keys.json, gebonden aan de naam, nooit meer getoond, en werkt direct. Een sleutel uit de app gaat voor dezelfde naam in de serveromgeving; **Uit app verwijderen** valt terug op de serverwaarde, als die er is. Elke wijziging wordt alleen met de naam gelogd. Wordt de auth-sleutel vervangen, dan zijn opgeslagen sleutels niet meer leesbaar: ze gaan uit (geen terugval op de serverwaarde) en staan als onleesbaar tot je ze opnieuw invult of verwijdert.
4. **Op de server** koppelt de beheerder Muse met de SDK en controleert met `musegadget doctor`. Vul hier geen koppelcodes in. De kaarten tonen wat nodig is voor GPT, Claude, Hermes, lokale Whisper/Piper en inkomende MCP. OpenAI-audio gebruikt OPENAI_API_KEY los van de chatkeuze. Kies de actieve agent, spraakdiensten en stem in de studio.

Beheerder: gebruik het privébestand van RELAY_PROVIDER_CONFIG (anders providers.json naast de app) en herstart. Voeg uitgaande MCP-tools en OAuth-bestemmingen alleen daar toe. Zie providers.example.json. In het voorbeeld hierboven is **Standaard** de eerste sleutelverwijzing en **Sleutel 2** het eerste alternatief. Zet nooit geheimen in namen, modellen of dit bestand. Waarden horen bij Sleutels of in de afgeschermde serviceomgeving. Combineer sleutelkeuze niet met OAuth.

Alleen keuzes zonder geheimen worden atomair opgeslagen in STATE_DIR/settings.json (0600; map 0700). Gebruik één app-proces. Een gewijzigde dienstdefinitie maakt eerdere keuzes voor die dienst ongeldig. Maak vóór een upgrade een back-up van de statusmap. Voor `python -m unittest test_settings` zijn geen echte inloggegevens nodig.

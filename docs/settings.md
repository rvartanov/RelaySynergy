# Services / Diensten

## English

Sign in as the owner. Open **Settings** (`/settings.html`). Services are grouped under AI agents, speech & voices and MCP & sign-in. Each service is one line with a quiet status icon and a summary (model, active key); tap it to open it, and only one opens at a time. The language switch changes only this page. Refresh rereads the running process, not the configuration file. **Ready** means that the local prerequisites were found. No messages, test audio or paid requests are sent by this page. In demo mode the page is read-only, key values are not shown and external services are disabled.

1. **Keys** sit inside the service that uses them (for example the OpenAI API key under GPT and under OpenAI speech; the card says when another service shares it). Add one or more keys with an optional name; the newest becomes active, and you can switch with the radio buttons or go back to the value set on the server. **Show** reveals a stored key to you; **Remove** asks once. Keys are stored AES-GCM encrypted with a subkey of the private auth key in STATE_DIR/keys.json, each bound to its key name and id, and take effect at once; only the signed-in owner can read them back. Changing the active key clears that conversation context. Every change is logged by key name only. If the auth key is replaced, stored keys can no longer be read: the active one is switched off (no fallback to the server value) until you pick another or add it again. Keys that no service uses any more appear under **Keys no longer used**, where you can remove them.
2. **Sign in (OAuth)** starts the service’s configured OAuth flow. Check the service and requested permissions, then return to Settings. “Signed in” does not guarantee validity or availability. Sign in again after expiry, sign-out or a server restart. **Sign out here** forgets the in-memory token across sessions; revoke access at the service itself. Where OAuth is not set up on the server, the button is greyed with the reason. ChatGPT owner sign-in does not provide API access.
3. **Save** under a service selects a pre-approved model and/or key name for that service. Finish ongoing calls first. Changes affect subsequent requests in the running process, including other tabs and HTTP MCP, and clear that service’s in-memory conversation context across channels, not the service’s own records. Restart an independent stdio process to pick up saved choices.
4. **Server setup**: the operator pairs Muse with its SDK and checks `musegadget doctor`; no pairing codes go into this page. For GPT, Claude, Hermes, local Whisper/Piper and incoming MCP, follow the server prerequisites on each card. OpenAI audio uses OPENAI_API_KEY independently from chat. Choose the active agent, speech engines and voice in the studio.

Operator: use the private file indicated by RELAY_PROVIDER_CONFIG (otherwise providers.json beside the app), then restart. Add outgoing MCP tools and OAuth destinations only there. See providers.example.json for registration examples. In the example below, the service offers a **Key name** choice between EXAMPLE_PRIMARY and EXAMPLE_SECONDARY; each name can hold its own keys. Never put secrets in names, models or this file. Supply values under the service in Settings or in the private service environment. Do not mix provider key selection with OAuth.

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

Log in als eigenaar. Open **Settings** (`/settings.html`). Diensten staan onder AI-agents, spraak en stemmen, en MCP en inloggen. Elke dienst is één regel met een rustig statusicoon en een samenvatting (model, actieve sleutel); tik erop om hem te openen, er staat er steeds één open. De taalkeuze geldt alleen voor deze pagina. Verversen leest de actieve instellingen, niet opnieuw het configuratiebestand. **Klaar** betekent dat de lokale vereisten gevonden zijn. Deze pagina stuurt geen berichten, testaudio of betaalde verzoeken. In demomodus is het scherm alleen-lezen, worden sleutels niet getoond en zijn externe diensten uitgeschakeld.

1. **Sleutels** staan bij de dienst die ze gebruikt (bijvoorbeeld de OpenAI API-sleutel bij GPT en bij OpenAI-spraak; de kaart zegt het als een andere dienst hem deelt). Voeg één of meer sleutels toe met een naam naar keuze; de nieuwste wordt actief en je wisselt met de keuzerondjes of gaat terug naar de waarde op de server. **Toon** laat een opgeslagen sleutel zien; **Verwijder** vraagt één keer. Sleutels worden AES-GCM-versleuteld met een afgeleide van de privé auth-sleutel bewaard in STATE_DIR/keys.json, elk gebonden aan sleutelnaam en id, en werken direct; alleen de ingelogde eigenaar kan ze teruglezen. Wisselen van actieve sleutel wist die gesprekscontext. Elke wijziging wordt alleen met de sleutelnaam gelogd. Wordt de auth-sleutel vervangen, dan zijn opgeslagen sleutels onleesbaar: de actieve gaat uit (geen terugval op de serverwaarde) tot je een andere kiest of hem opnieuw toevoegt. Sleutels die geen dienst meer gebruikt staan onder **Sleutels die niet meer gebruikt worden**, waar je ze kunt verwijderen.
2. **Inloggen (OAuth)** opent de vooraf ingestelde OAuth-aanmelding. Controleer de dienst en gevraagde rechten en ga daarna terug naar de instellingen. “Ingelogd” garandeert geen toegang of bereikbaarheid. Log opnieuw in na verlopen, uitloggen of een herstart. **Hier uitloggen** vergeet het token voor alle sessies; trek de rechten bij de dienst zelf in. Is OAuth op de server niet ingesteld, dan is de knop grijs met de reden. Inloggen als eigenaar met ChatGPT geeft geen API-toegang.
3. **Opslaan** bij een dienst kiest een vooraf toegestaan model of sleutelnaam. Beëindig eerst lopende gesprekken. De wijziging geldt vanaf het volgende verzoek in dit proces, ook in andere tabbladen en via HTTP-MCP, en wist de lokale gesprekscontext van deze dienst op alle kanalen, niet de gegevens bij de aanbieder. Herstart een afzonderlijk stdio-proces om de keuzes over te nemen.
4. **Op de server** koppelt de beheerder Muse met de SDK en controleert met `musegadget doctor`. Vul hier geen koppelcodes in. De kaarten tonen wat nodig is voor GPT, Claude, Hermes, lokale Whisper/Piper en inkomende MCP. OpenAI-audio gebruikt OPENAI_API_KEY los van de chatkeuze. Kies de actieve agent, spraakdiensten en stem in de studio.

Beheerder: gebruik het privébestand van RELAY_PROVIDER_CONFIG (anders providers.json naast de app) en herstart. Voeg uitgaande MCP-tools en OAuth-bestemmingen alleen daar toe. Zie providers.example.json. In het voorbeeld hierboven biedt de dienst een keuze **Sleutelnaam** tussen EXAMPLE_PRIMARY en EXAMPLE_SECONDARY; elke naam kan eigen sleutels hebben. Zet nooit geheimen in namen, modellen of dit bestand. Waarden horen bij de dienst in de instellingen of in de afgeschermde serviceomgeving. Combineer sleutelkeuze niet met OAuth.

Alleen keuzes zonder geheimen worden atomair opgeslagen in STATE_DIR/settings.json (0600; map 0700). Gebruik één app-proces. Een gewijzigde dienstdefinitie maakt eerdere keuzes voor die dienst ongeldig. Maak vóór een upgrade een back-up van de statusmap. Voor `python -m unittest test_settings` zijn geen echte inloggegevens nodig.

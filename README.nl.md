# RelaySynergy

<img src="brand/mark-dark.svg" width="128" height="128" alt="RelaySynergy: een spraakgolf die eindigt in een stip">

[English](README.md) · [Checklist voor gebruik](docs/production-readiness.md) · [Beheer](docs/operations.md) · [Beveiliging](SECURITY.md)

RelaySynergy is een spraakstudio en MCP-brug voor Linux, voor één eigenaar. Kies los van elkaar de AI, de spraakherkenning en de stem. Gebruik de web-app op je telefoon of computer. Er is nog geen versie uitgebracht: beschouw het als een voorproef en loop eerst de [checklist voor gebruik](docs/production-readiness.md) na. Korte naam: RLS. De Linux-dienst heet `relaysynergy.service`.

| Stand | Spraak in | AI | Spraak uit |
| --- | --- | --- | --- |
| In stappen | Lokale faster-whisper, OpenAI of een vergelijkbare dienst | Muse, Claude, Hermes Agent, GPT, een lokaal model of een MCP-tool op afstand | Piper, een stem van je apparaat, OpenAI, ElevenLabs of een vergelijkbare PCM-dienst |
| OpenAI Live | OpenAI Realtime | De gekozen agent, via een functieaanroep | Realtime-stem |
| Muse Live | Gekoppelde Muse Gadget SDK | De hoofdchat van Muse | Audio van Muse |

In stappen stuurt een beurt na ongeveer 720 ms stilte, met een grens van 44 seconden, en wacht op het hele antwoord. **Audio overslaan** stopt het voorlezen. Tijdens verwerken en voorlezen luistert de app niet. OpenAI Live gebruikt spraakdetectie op de server en laat zich onderbreken, maar kan woorden anders zeggen of weglaten. Wacht op het antwoord voordat je iets nieuws vraagt. Een gesprek beëindigen haalt een verstuurde opdracht niet terug.

## Agents en MCP

- **Muse:** bij voorkeur via een [muse-mcp](https://github.com/niclydon/muse-mcp)-dienst naast de gekoppelde [Muse Gadget SDK](https://github.com/facebookincubator/muse-gadget-sdk/tree/main/linux). Stel `MUSE_MCP_URL`, `MUSE_MCP_SECRET_FILE` (bestand met het origin secret, modus 600, buiten de checkout) en eventueel `MUSE_CHAT` (een toegestane chatnaam, standaard `Main chat`) in. RelaySynergy heeft dan geen toegang tot de gadget-socket of koppelgegevens nodig. Zonder `MUSE_MCP_URL` valt de brug terug op de musegadget-CLI.
- **Muse Live:** de officiële Muse Gadget SDK met een gekoppeld apparaat en een toegestaan gesprek; zet `MUSE_VM_ID` op het juiste VM-id. Koppelen gebeurt in de Muse-app.
- **Anthropic (Claude), OpenAI (GPT), Google (Gemini), xAI (Grok), OpenRouter:** voeg in Instellingen een API-sleutel toe, of zet `ANTHROPIC_API_KEY`, `OPENAI_CHAT_KEY`, `GEMINI_API_KEY`, `XAI_API_KEY` of `OPENROUTER_API_KEY` op de server. Model en denkniveau kies je per sleutel in Instellingen; `CLAUDE_MODEL`, `OPENAI_CHAT_MODEL`, `GEMINI_MODEL`, `XAI_MODEL` en `OPENROUTER_MODEL` bepalen met welk model een sleutel begint. Berichten gaan naar die aanbieder, gebruik wordt op de sleutel afgerekend en het gesprek staat los van de chatapp van de aanbieder.
- **Lokale server:** zet in `LOCAL_AI_URL` het volledige OpenAI-compatibele adres van je eigen server, bijvoorbeeld `http://127.0.0.1:11434/v1/chat/completions`, en in `LOCAL_AI_MODEL` een model dat daar staat. `LOCAL_AI_KEY` is niet verplicht.
- **Hermes Agent:** `HERMES_URL` met het volledige adres, plus `HERMES_KEY` en `HERMES_MODEL` als de server die vraagt.
- **OpenAI-stem:** `OPENAI_API_KEY` is de stemsleutel voor spraak en OpenAI Live; `OPENAI_REALTIME_MODEL` is het beginmodel voor OpenAI Live. GPT als agent gebruikt een eigen `OPENAI_CHAT_KEY`. Dit is betaald API-gebruik en geen overname van een ChatGPT-gesprek.
- **Andere diensten:** neem uit [providers.example.json](providers.example.json) over wat je nodig hebt in een privébestand `providers.json` en herstart de dienst. De [Engelse tabel](README.md#agent-setup) beschrijft de soorten.
- **Inkomende MCP:** `list_agents`, `ask_agent` en `ask_muse`, via lokale stdio of HTTP met een aparte inlog voor machinegebruik. Zet in `MCP_TOKEN_EXPIRES` (JJJJ-MM-DD) de laatste dag (UTC) waarop die inlog mag werken, bijvoorbeeld een half jaar vooruit; zonder datum verloopt hij niet. Een MCP-client die OAuth vereist, heeft een aparte OAuth-gateway nodig.

Ga in de app naar [**Instellingen**](docs/settings.md) voor AI en spraak. OAuth start alleen bij daarvoor ingestelde diensten. Zet sleutels en modelbestanden nooit in de repo of in een chat.

## Installatie

Gebruik Linux met een aparte gebruiker zonder beheerdersrechten, Python 3.11/3.12 en FFmpeg als je Piper gebruikt. Met `sh setup.sh --local` installeer je de vastgezette Python-pakketten zonder een dienst te starten. Volg [de Engelse installatie-instructies](README.md#install-and-upgrade) en [de aanmeldgids](docs/auth.md) voor aanmelding, veilige opslag en systeemservice. Open de app alleen lokaal of via een privé-HTTPS-proxy. Met `DEMO=1` echoot de app alleen en benadert hij geen dienst; zet `DEMO=0` als de diensten zijn ingesteld. Whisper gebruikt dan alleen geïnstalleerde modellen, tenzij `WHISPER_LOCAL_ONLY=0`.

## Upgraden

Volg [de upgrade- en terugvalinstructies](docs/upgrades.md). Werk als de bestaande dienstgebruiker, vanaf een schone checkout en met de volledige SHA van een onafhankelijk beoordeelde commit. Test eerst op een aparte installatie. De vorige versie en de private configuratie blijven het herstelpunt.

## Privacy en controles

Wie bij de brug kan, kan de ingeschakelde agents opdrachten geven, ook met gevolgen. Laat goedkeuring in die agents aanstaan en typ opdrachten die ertoe doen. Zet de server nooit rechtstreeks op internet. Audio gaat naar de gekozen spraakdienst en berichten naar de gekozen agent. De chatgeschiedenis (tot 20 berichten per agent en kanaal) staat alleen in het geheugen en verdwijnt bij een herstart. Uitloggen wist de tokens van aanbieders.

De tests gebruiken nagemaakte diensten. Een geslaagde test bevestigt dus geen echte OAuth-koppeling, Muse-koppeling of microfoon; de [checklist voor gebruik](docs/production-readiness.md) noemt wat je zelf controleert. Meld beveiligingsproblemen privé, zie [SECURITY.md](SECURITY.md).

## Licentie

MIT, zie [LICENSE](LICENSE).

De Python-pakketten uit `requirements*.lock` worden geïnstalleerd, niet meegeleverd, en houden hun eigen licentie. Piper (`piper-tts`) valt onder GPL-3.0-or-later en draait als apart programma. Spraakmodellen en stemmen, de Muse Gadget SDK en muse-mcp download je apart, met eigen voorwaarden; bekijk die vóór gebruik. De bestanden in `web/ds/` komen uit het MegaVibe design system.

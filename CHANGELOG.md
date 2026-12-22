# Changelog

## Unreleased / Niet uitgebracht

- Python packages updated, with MCP SDK 2 for incoming and outgoing MCP; a failing remote MCP tool now says so. / Python-pakketten bijgewerkt, met MCP SDK 2 voor inkomend en uitgaand MCP; een mislukte externe MCP-tool wordt nu duidelijk gemeld.
- Hardening: adding a passkey takes a new authenticator code; failed sign-ins block only the client that made them; request bodies are bounded and read before the session check; a spoken turn is not sent after sign-out; provider answers are limited by the bytes received; connecting a provider is a POST from the page itself; `--muse-wheel` needs `--muse-sha256`. / Extra beveiliging: een passkey toevoegen vraagt een nieuwe code; mislukte pogingen blokkeren alleen het apparaat zelf; verzoeken hebben een maximale grootte en zijn binnen vóór de sessiecontrole; na uitloggen gaat er geen gesproken beurt meer weg; antwoorden van aanbieders zijn begrensd op ontvangen bytes; koppelen gaat via een POST van de pagina zelf; `--muse-wheel` vraagt `--muse-sha256`.
- Installer and updater accept a readiness answer only when the service's own process holds the port. / Installatie en update keuren de dienst pas goed als het eigen proces de poort bezet.
- OpenAI Live sends each spoken turn at most once: the relay asks for every response itself and ties it to that turn, so a repeated or unexpected tool call no longer repeats an action. An interrupted sentence joins the next one. / OpenAI Live verstuurt elke gesproken beurt hooguit één keer; een herhaalde of onverwachte aanroep herhaalt geen actie meer. Een onderbroken zin gaat mee met de volgende.
- The studio says plainly why Muse Live is unavailable. / De studio zegt duidelijk waarom Muse Live nog niet kan.
- Language "Auto" (the default): the interface follows the device or browser language, and speech recognition detects the spoken language. / Taal "Automatisch" (standaard): de interface volgt het apparaat, spraakherkenning herkent de gesproken taal.
- The interface uses the shared design system (vendored in `web/ds/`, house palette, light and dark follow the device). / De interface gebruikt de gedeelde huisstijl; licht en donker volgen het apparaat.
- Interface text comes from one Dutch catalogue (`web/i18n/nl.json`); the studio also opens in the language saved in Settings. / Alle interfacetekst komt uit één Nederlandse catalogus; de studio volgt de taal uit Instellingen.
- Pages tell search engines not to index them (`X-Robots-Tag`); CI adds a ruff lint and a privacy check; repository rules, security tier and licence are stated. / Pagina's worden niet geïndexeerd; CI controleert ook lint en privacy.
- Account security (add a passkey, sign out) moves into Settings under Account. / Accountbeveiliging staat nu in Instellingen onder Account.
- Model choice per key: each key keeps its own models, fetched from the provider with that key; switching the active key switches its models. / Modelkeuze per sleutel, opgehaald bij de dienst.
- The studio choices (agent, mode, speech, language, voice) and the Settings language are kept on the server, so every device starts the same. The Realtime relay to the chosen agent is called "OpenAI Live". GPT as an agent needs its own OPENAI_CHAT_KEY; the voice key (OPENAI_API_KEY) is never used for agent tasks. / Studiokeuzes en taal staan op de server en gelden op elk apparaat.
- Settings: AI providers show their connection (API key, OAuth, MCP; Muse also local SDK, with chat choice); voices offer Whisper model size with in-app download, OpenAI speech and Realtime models, and Piper pace. Stored in preferences.json, also snapshotted by the updater. / Instellingen: koppeling per AI-aanbieder en opties per stem.
- Settings lists each service once, as a collapsible line; keys (several per key name, named, one active), OAuth sign-in and model sit inside the service. Keys are stored encrypted, readable by the signed-in owner, and need no authenticator code. The updater also snapshots keys.json. / Instellingen toont elke dienst één keer, inklapbaar; sleutels (meerdere, met naam, één actief), OAuth en model staan bij de dienst. Versleuteld opgeslagen, zichtbaar voor de eigenaar, zonder authenticator-code.
- Talk to Muse through a muse-mcp service (`MUSE_MCP_URL`, `MUSE_MCP_SECRET_FILE`, `MUSE_CHAT`) instead of the local musegadget socket; chained voice works with local Whisper/Piper or OpenAI speech. / Muse via een muse-mcp-dienst; gekoppelde spraak werkt met lokale of OpenAI-spraak.
- Rename the Linux service to `relaysynergy.service` (short name RLS); older installs migrate once.
- Use RelaySynergy as the product name while preserving the existing repository and service identity.
- Bound Realtime turns and deduplicate repeated function-call events before dispatching requests.
- Document provider acceptance, private deployment and conditions for release.
- Add owner sign-in with Argon2id passwords and TOTP or verified passkeys, with a separate hashed MCP credential.
- Add an owner-only bilingual settings page for configured speech, AI and MCP providers and OAuth.
- Stage locked Linux upgrades and check service readiness before accepting them; restore the previous service on failure.
- Pin dependencies by hash; update the MCP SDK to 1.30.0 and add CI tests, dependency auditing and secret scanning.

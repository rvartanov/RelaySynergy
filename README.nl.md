# RelaySynergy

[English](README.md) · [Productiechecklist](docs/production-readiness.md) · [Beheer](docs/operations.md) · [Beveiliging](SECURITY.md)

RelaySynergy is een privé-spraakstudio en MCP-brug voor één eigenaar. Kies los van elkaar de AI, spraakherkenning en stem. Korte naam: RLS. De Linux-dienst heet `relaysynergy.service`. Dit is een releasekandidaat, niet een live productie-uitrol.

- **Keten:** spraak → tekst → gekozen agent → spraak. Gebruik bijvoorbeeld Whisper en Piper lokaal, of een geselecteerde externe dienst.
- **OpenAI Live:** realtime audio via de OpenAI API met de gekozen agent erachter. Dit is betaald API-gebruik en geen overname van een bestaande ChatGPT-oproep.
- **Muse:** bij voorkeur via een [muse-mcp](https://github.com/niclydon/muse-mcp)-dienst naast de gekoppelde Muse Gadget SDK. Stel `MUSE_MCP_URL`, `MUSE_MCP_SECRET_FILE` (bestand met het origin secret, modus 600, buiten de checkout) en eventueel `MUSE_CHAT` (een toegestane chatnaam, standaard `Main chat`) in. RelaySynergy heeft dan geen toegang tot de gadget-socket of koppelgegevens nodig. Zonder `MUSE_MCP_URL` valt de brug terug op de musegadget-CLI.
- **Muse Live:** de officiële Muse Gadget SDK met een gekoppeld apparaat en toegestane call. De Muse-app blijft verantwoordelijk voor koppelen.
- **MCP:** lokale stdio of HTTP met een aparte inlog voor machinegebruik. Zet in `MCP_TOKEN_EXPIRES` (JJJJ-MM-DD) de laatste dag (UTC) waarop die inlog mag werken, bijvoorbeeld een half jaar vooruit; zonder datum verloopt hij niet. De ChatGPT Live-route zonder aparte audio-API vereist een bruikbare MCP-koppeling in de betreffende ChatGPT-client; dit is een afzonderlijke acceptatietest.

Ga in de app naar [**Instellingen**](docs/settings.md) voor AI, spraak, Muse en MCP. OAuth start alleen bij daarvoor ingestelde diensten. Leg sleutels en modelbestanden bij de beheerder neer, niet in de repo of in een chat.

## Installatie

Gebruik Linux met een aparte gebruiker zonder beheerdersrechten, Python 3.11/3.12 en FFmpeg als je Piper gebruikt. Met `sh setup.sh --local` installeer je de vastgezette Python-pakketten zonder een dienst te starten. Volg [de Engelse installatie-instructies](README.md#install-and-upgrade) en [de aanmeldgids](docs/auth.md) voor aanmelding, veilige opslag en systeemservice. Open de app alleen lokaal of via een privé-HTTPS-proxy. Zet de demo niet automatisch om naar externe providers.

## Upgraden

Volg [de upgrade- en terugvalinstructies](docs/upgrades.md). Werk als de bestaande dienstgebruiker, vanaf een schone checkout en met de volledige SHA van een onafhankelijk beoordeelde commit. Test eerst op een aparte installatie. De vorige versie en de private configuratie blijven het herstelpunt.

## Status

Lokale tests gebruiken fictieve accounts en gesprekken. Een werkende mock is geen bevestiging van een echte OAuth-koppeling, Muse-pairing of browsermicrofoon. Zie de [productiechecklist](docs/production-readiness.md) voor de resterende controles. Meld problemen privé bij de beheerder.

## Licentie

MIT, zie [LICENSE](LICENSE).

De Python-pakketten uit `requirements*.lock` worden geïnstalleerd, niet meegeleverd, en houden hun eigen licentie. Piper (`piper-tts`) valt onder GPL-3.0-or-later en draait als apart programma. Spraakmodellen en stemmen, de Muse Gadget SDK en muse-mcp download je apart, met eigen voorwaarden; bekijk die vóór gebruik. De bestanden in `web/ds/` komen uit het MegaVibe design system.

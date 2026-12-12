# RelaySynergy

[English](README.md) · [Productiechecklist](docs/production-readiness.md) · [Beveiliging](SECURITY.md)

RelaySynergy is een privé-spraakstudio en MCP-brug voor één eigenaar. Kies los van elkaar de AI, spraakherkenning en stem. De GitHub-repo en de Linux-servicenaam behouden de naam VibeRelay. Dit is een releasekandidaat, niet een live productie-uitrol.

- **Keten:** spraak → tekst → gekozen agent → spraak. Gebruik bijvoorbeeld Whisper en Piper lokaal, of een geselecteerde externe dienst.
- **OpenAI Live:** realtime audio via de OpenAI API met de gekozen agent erachter. Dit is betaald API-gebruik en geen overname van een bestaande ChatGPT-oproep.
- **Muse Live:** de officiële Muse Gadget SDK met een gekoppeld apparaat en toegestane call. De Muse-app blijft verantwoordelijk voor koppelen.
- **MCP:** lokale stdio of HTTP met een aparte inlog voor machinegebruik. De ChatGPT Live-route zonder aparte audio-API vereist een bruikbare MCP-koppeling in de betreffende ChatGPT-client; dit is een afzonderlijke acceptatietest.

Ga in de app naar [**Instellingen**](docs/settings.md) voor AI, spraak, Muse en MCP. OAuth start alleen bij daarvoor ingestelde diensten. Leg sleutels en modelbestanden bij de beheerder neer, niet in de repo of in een chat.

## Installatie

Gebruik Linux met een aparte gebruiker zonder beheerdersrechten, Python 3.11/3.12 en FFmpeg als je Piper gebruikt. Met `sh setup.sh --local` installeer je de vastgezette Python-pakketten zonder een dienst te starten. Volg [de Engelse installatie-instructies](README.md#install-and-upgrade) en [de aanmeldgids](docs/auth.md) voor aanmelding, veilige opslag en systeemservice. Open de app alleen lokaal of via een privé-HTTPS-proxy. Zet de demo niet automatisch om naar externe providers.

## Upgraden

Volg [de upgrade- en terugvalinstructies](docs/upgrades.md). Werk als de bestaande dienstgebruiker, vanaf een schone checkout en met de volledige SHA van een onafhankelijk beoordeelde commit. Test eerst op een aparte installatie. De vorige versie en de private configuratie blijven het herstelpunt.

## Status

Lokale tests gebruiken fictieve accounts en gesprekken. Een werkende mock is geen bevestiging van een echte OAuth-koppeling, Muse-pairing of browsermicrofoon. Zie de [productiechecklist](docs/production-readiness.md) voor de resterende controles. Meld problemen privé bij de beheerder.

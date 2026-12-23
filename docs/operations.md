# Operations / Beheer

## English

### Service restrictions

`install-linux.sh` writes a user unit with `NoNewPrivileges`, a private umask and limits on personality, real-time scheduling, setuid files, foreign system calls and socket types. Existing installations keep their own unit; an operator can add the same lines and restart the service.

For a system unit with its own unprivileged `User=`, add these as well and test a call, a model download and the Muse connection afterwards:

```ini
ProtectSystem=strict
ReadWritePaths=/absolute/path/to/checkout /absolute/path/to/state
PrivateTmp=yes
CapabilityBoundingSet=
MemoryMax=4G
```

Also list under `ReadWritePaths` the model cache, if Whisper models are downloaded from Settings, and the configuration directory of the Muse Gadget SDK, if this user is paired with it. Do not set `PrivateUsers=yes`: the updater can then not confirm that the service holds its own port, and it refuses to start. Above `MemoryMax` the whole service is stopped, and a Whisper model needs more memory than its file size: measure a long turn with your largest model and leave ample room.

### Failed sign-ins

The app logs one line per security event to the service journal:

```text
ts=1790000000 actor=unknown action=totp target=auth outcome=failed client=192.0.2.10
```

`outcome` is `failed` for a wrong credential and `throttled` when the app refuses further attempts. For IPv6, `client` is the /64 network. Enable a jail only if the proxy **replaces** forwarded client addresses (`X-Forwarded-For`); otherwise a caller chooses the address and can get anyone banned. The jail belongs on the machine where the proxy runs. Example for a system unit:

```ini
# /etc/fail2ban/filter.d/relaysynergy.conf
[Definition]
failregex = ^[^=]*\bts=\d+ actor=unknown action=\S+ target=auth outcome=(?:failed|throttled) client=<SUBNET>\s*$
journalmatch = _SYSTEMD_UNIT=relaysynergy.service

# /etc/fail2ban/jail.d/relaysynergy.conf
[relaysynergy]
enabled = true
backend = systemd
filter = relaysynergy
port = http,https
maxretry = 8
findtime = 10m
bantime = 1h
```

The installer makes a **user** unit. Its lines are in the user journal, which fail2ban does not read by default: use `backend = systemd[journalflags=1]` and `journalmatch = _SYSTEMD_USER_UNIT=relaysynergy.service`. Before you enable the jail, make one wrong sign-in and check with `fail2ban-regex` that it reports exactly that match; without a match the jail does nothing.

The same events, without refused requests (`throttled` and `rejected`), are stored as one JSON row each in `STATE_DIR/audit/YYYY-MM.jsonl` (0600). The app only adds rows and removes a month after 13 months. Rows never hold secrets, messages or typed text. If a row cannot be written, the app reports that in the journal and keeps working.

### Quantum-safe encryption

Traffic that is recorded today can be decrypted later, so both sides of the app should offer the hybrid key exchange `X25519MLKEM768`:

- **Towards the browser** the proxy decides. Caddy 2.10 or newer offers it by default; do not set `curves`.
- **Towards providers** the Python of the installation decides. `.venv/bin/python -c "import ssl; print(ssl.OPENSSL_VERSION)"` must show OpenSSL 3.5 or newer. With an older one the app works, but without this protection: use a newer Python build of the same version.

### Backup and restore

Back up every day, encrypted before it leaves the machine, with at least 7 daily, 4 weekly and 6 monthly copies:

1. The owner database, through SQLite's own backup, with `umask 077` set (the app refuses a readable copy): `sqlite3 "$STATE_DIR/auth.db" ".backup '/private/staging/auth.db'"`.
2. `settings.json`, `preferences.json`, `keys.json` and the `audit/` directory from `STATE_DIR`, plus the private `.env` and `providers.json`.
3. The auth key **separately**, not in the same backup. Without it the database and the stored keys cannot be read; together with the backup it opens everything.

Not included, and to be set up again after a restore: the Muse pairing, Whisper models, Piper voices and provider sign-ins (OAuth lives in memory only).

Use a tool that encrypts and prunes, such as restic, borg or age with your own rotation. Delete the staging copy afterwards.

Test a restore after the first backup, then every quarter and after a change to the backup: put the files in a new private directory (0700, files 0600) on a machine without the live service, put the key in a **separate** private directory outside the state directory and the checkout, point `STATE_DIR` and `AUTH_KEY_FILE` at the copies and run `.venv/bin/python auth.py check`. It must print `Ready`. After restoring over a live installation, run `auth.py recover` before you reopen access: an old database can bring back old sessions.

## Nederlands

### Beperkingen van de dienst

`install-linux.sh` maakt een gebruikersunit met `NoNewPrivileges`, een private umask en beperkingen op personality, realtime-planning, setuid-bestanden, vreemde systeemaanroepen en sockettypen. Bestaande installaties houden hun eigen unit; een beheerder kan dezelfde regels toevoegen en de dienst herstarten.

Voeg voor een systeemunit met een eigen gebruiker zonder rechten (`User=`) ook het eerste blok hierboven toe. Test daarna een gesprek, een modeldownload en de koppeling met Muse. Zet bij `ReadWritePaths` ook de modelcache, als je Whisper-modellen via Instellingen downloadt, en de configuratiemap van de Muse Gadget SDK, als deze gebruiker daarmee gekoppeld is. Gebruik geen `PrivateUsers=yes`: de updater kan dan niet bevestigen dat de dienst zijn eigen poort bezet en weigert te starten. Boven `MemoryMax` stopt de hele dienst, en een Whisper-model gebruikt meer geheugen dan het bestand groot is: meet een lange beurt met je grootste model en houd ruim marge.

### Mislukte aanmeldingen

De app schrijft per beveiligingsgebeurtenis één regel naar het journaal van de dienst, zoals in het voorbeeld hierboven. `outcome` is `failed` bij een foute aanmelding en `throttled` als de app verdere pogingen weigert. Bij IPv6 is `client` het /64-netwerk. Zet een jail alleen aan als de proxy doorgegeven klantadressen (`X-Forwarded-For`) **vervangt**; anders kiest de aanvrager zelf het adres en kan die iedereen laten blokkeren. De jail hoort op de machine waar de proxy draait. Het voorbeeld hierboven is voor een systeemunit. Het installatiescript maakt een **gebruikersunit**; die regels staan in het gebruikersjournaal, dat fail2ban standaard niet leest. Gebruik dan `backend = systemd[journalflags=1]` en `journalmatch = _SYSTEMD_USER_UNIT=relaysynergy.service`. Doe vóór het aanzetten één foute aanmelding en controleer met `fail2ban-regex` dat precies die gevonden wordt; zonder treffer doet de jail niets.

Dezelfde gebeurtenissen, zonder geweigerde verzoeken (`throttled` en `rejected`), staan als één JSON-regel per stuk in `STATE_DIR/audit/JJJJ-MM.jsonl` (0600). De app voegt alleen regels toe en verwijdert een maand na 13 maanden. Er staan nooit sleutels, berichten of getypte tekst in. Lukt het schrijven niet, dan meldt de app dat in het journaal en werkt hij door.

### Kwantumveilige versleuteling

Verkeer dat nu wordt opgenomen, kan later worden ontsleuteld. Daarom horen beide kanten van de app de hybride sleuteluitwisseling `X25519MLKEM768` aan te bieden:

- **Naar de browser** bepaalt de proxy dat. Caddy 2.10 of nieuwer biedt het standaard aan; stel `curves` niet in.
- **Naar aanbieders** bepaalt de Python van de installatie dat. `.venv/bin/python -c "import ssl; print(ssl.OPENSSL_VERSION)"` moet OpenSSL 3.5 of nieuwer tonen. Met een oudere versie werkt de app, maar zonder deze bescherming: gebruik dan een nieuwere Python-build van dezelfde versie.

### Back-up en herstel

Maak elke dag een back-up, versleuteld voordat hij de machine verlaat, en bewaar minstens 7 dagelijkse, 4 wekelijkse en 6 maandelijkse kopieën:

1. De eigenaarsdatabase via de back-upfunctie van SQLite zelf (commando hierboven), met `umask 077`; de app weigert een leesbare kopie.
2. `settings.json`, `preferences.json`, `keys.json` en de map `audit/` uit `STATE_DIR`, plus de privébestanden `.env` en `providers.json`.
3. De auth-sleutel **apart**, niet in dezelfde back-up. Zonder die sleutel zijn de database en de opgeslagen sleutels onleesbaar; samen met de back-up geeft hij toegang tot alles.

Niet inbegrepen, en na herstel opnieuw in te richten: de koppeling met Muse, Whisper-modellen, Piper-stemmen en aanmeldingen bij aanbieders (OAuth staat alleen in het geheugen).

Gebruik een programma dat versleutelt en opruimt, zoals restic, borg of age met een eigen rotatie. Verwijder daarna de tijdelijke kopie.

Test het herstel na de eerste back-up, daarna elk kwartaal en na een wijziging aan de back-up: zet de bestanden in een nieuwe privémap (0700, bestanden 0600) op een machine zonder de draaiende dienst, zet de sleutel in een **aparte** privémap buiten de datamap en de checkout, laat `STATE_DIR` en `AUTH_KEY_FILE` naar de kopieën wijzen en voer `.venv/bin/python auth.py check` uit. Het antwoord moet `Ready` zijn. Voer na herstel over een draaiende installatie eerst `auth.py recover` uit: een oude database kan oude sessies terugbrengen.

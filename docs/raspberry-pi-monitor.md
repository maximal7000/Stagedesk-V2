# Stagedesk-Monitor auf einem Raspberry Pi einrichten

Der Pi zeigt nach dem Einschalten (auch nach Stromausfall) automatisch im
Vollbild die Stagedesk-Monitorseite, ohne Mauszeiger. Der **Stagedesk-Agent**
richtet Kiosk, Neustart und TV-Steuerung selbst ein, meldet Zustand und
Telemetrie an den Server und führt Befehle und Updates aus. Gesteuert wird
alles im Signage-Admin (`/signage-admin`; `/monitor-admin` leitet dorthin).

Neuer Weg: SD-Karte schreiben, ein Befehl auf dem Pi, im Admin koppeln.
Wer den Agent nicht nutzen kann, findet die Handeinrichtung ab Abschnitt
"Ohne Agent (alt)".

## Mit Agent (empfohlen)

### Voraussetzungen

- Raspberry Pi (3/4/5) + Netzteil, microSD-Karte **mind. 16 GB**
- HDMI-Monitor/TV, der **eingeschaltet** ist (sonst findet `cage` keinen Ausgang)
- Recht `signage.devices` im Admin (zum Koppeln und für Befehle)

### 1. SD-Karte schreiben

1. **Raspberry Pi Imager** öffnen.
2. OS wählen: **Raspberry Pi OS (Legacy, Bookworm) Lite (64-bit)**. Die
   Legacy-Variante steht in der Imager-Liste unter den weiteren Raspberry-Pi-OS-Images.
   Der Standard im Imager, **Trixie Lite (64-bit)**, läuft auch, ist aber noch
   nicht auf echter Hardware geprüft; `install.sh` weist darauf hin.
3. Einstellungen bearbeiten:
   - **Hostname**, z. B. `rpi-monitor-mensa`
   - **SSH aktivieren**
   - **Benutzer `pi`** mit Passwort (der Kiosk-Dienst braucht `pi` mit der ID 1000)
   - **WLAN** (SSID, Passwort, Land `DE`) oder LAN-Kabel
   - **Zeitzone** `Europe/Berlin`
4. Karte in den Pi stecken, Strom dran, per SSH anmelden.

### 2. Agent installieren

```bash
curl -fsSL https://stagedesk.t410.de/api/signage/agent/install.sh | sudo bash
```

Die alte URL `…/api/monitor/agent/install.sh` funktioniert weiter. Bereits
installierte Pis nutzen bis zum nächsten Agent-Update die alten Pfade
(`/api/monitor/…`, `/ws/monitor/…`); das geht dauerhaft.

Das Skript installiert die Pakete (`cage`, `chromium`, `cec-utils`, `ddcutil`,
`wlr-randr`, `grim`, `iw` und weitere), lädt das Agent-Paket vom Server und
prüft die SHA-256-Summe, legt `stagedesk-agent.service` und
`stagedesk-kiosk.service` an, macht den Mauszeiger unsichtbar, maskiert den
Login-Getty auf tty1 und schaltet die alten Dienste ab (Dateien bleiben
liegen). Es ist idempotent: ein zweiter Lauf aktualisiert Paket und Dienste und
behält die Kopplung. Ein neuer Pi braucht danach keine Handarbeit mehr.

Zum Testen gegen einen anderen Server:

```bash
curl -fsSL https://<server>/api/signage/agent/install.sh | sudo STAGEDESK_SERVER=https://<server> bash
```

### 3. Koppeln

1. Der Bildschirm zeigt einen Kopplungscode.
2. Im Admin auf der Übersicht **Bildschirm koppeln**, Code eingeben, vorhandenen
   Bildschirm wählen oder neu anlegen (Name, Ort), **Koppeln**.
3. Der Pi bekommt einmalig seinen Geräte-Token und zeigt danach die Anzeige.
   Die Kiosk-URL muss nicht mehr von Hand eingetragen werden.
4. Im Bildschirm-Detail unter "Ein- und Ausschalten" die Power-Methode
   einstellen (CEC, HDMI, Hybrid oder DDC/CI) und mit **Bildschirm an** und
   **Bildschirm aus** prüfen. Hintergründe zu den Methoden stehen in den
   Abschnitten 9, 9a und 9b unten.

### 4. Betrieb

- **Befehle** im Bildschirm-Detail, Box "Gerät": Neu laden, Browser neu
  starten, Pi neu starten, Bildschirm an/aus, Jetzt aktualisieren, Screenshot
  aufnehmen, Testbild. Ein Befehl an ein Gerät ohne Verbindung bleibt 5 Minuten
  offen und wird beim Verbinden gesendet.
- **Protokoll** im Bildschirm-Detail: Ereignisse und Befehle der letzten 90 Tage.
- **Updates:** Zeitfenster und täglicher Neustart pro Bildschirm im Admin.
  Der Agent aktualisiert bei Terminen, Klausuren, Notfall oder On-Air nicht.
- **Entkoppeln** oder **Token zurückziehen** im Bildschirm-Detail. Der Pi zeigt
  danach wieder einen neuen Kopplungscode.
- **Selbst-Update des Agents** ersetzt den Code samt Kiosk-Skript; das neue
  Kiosk-Skript gilt ab dem nächsten Start des Kiosk. Änderungen an den
  systemd-Diensten kommen erst an, wenn `install.sh` auf dem Pi erneut läuft
  (derselbe Befehl wie oben, die Kopplung bleibt).
- **Bildausgabe** im Bildschirm-Detail (ab Agent 1.3.0): **Auflösung** (Liste
  der Modi, die der Pi meldet; leer = was der Bildschirm bevorzugt) und
  **Drehung** (90° oder 270° für hochkant montierte Bildschirme; die
  Ausrichtung unter "Anzeige" stellt sich mit um). Der Agent schreibt beides
  nach `/etc/stagedesk-agent/kiosk.env`, `kiosk.sh` setzt es mit `wlr-randr`,
  bevor Chromium startet. Ein Modus, den der Bildschirm ablehnt, ändert nichts.
  Pi 4 mit 4K und 60 Hz braucht `hdmi_enable_4kp60=1` in
  `/boot/firmware/config.txt`.
- **Keine Chromium-Hinweise** auf dem Bildschirm: Der Agent (ab 1.4.0) legt
  beim Start die Policy `/etc/chromium/policies/managed/stagedesk.json` an
  (keine Übersetzung, kein Werbe-Datenschutz-Dialog, keine Fragen zu
  Passwörtern, Ausfüllen, Benachrichtigungen, Standort, Standardbrowser oder
  Anmeldung; Videos dürfen ohne Klick starten) und startet den Kiosk einmal
  neu, wenn sich die Datei geändert hat. Liste: `BROWSER_POLICY` in
  `agent/stagedesk_agent/kiosk.py`.
- **Philips über RS232** (ab Agent 1.9.0, Power-Methode „Seriell (SICP)“):
  USB-Seriell-Adapter an den Pi, Kabel an **RS232 IN** des Bildschirms (OUT
  reicht nur an einen weiteren Bildschirm weiter). `ls -l /dev/serial/by-id/`
  zeigt den Adapter. Im Bildschirm-Detail die Power-Prüfung starten; die Zeile
  „Seriell (SICP)“ nennt Modell und Zustand. Anschluss leer lassen (erster
  Adapter), Monitor-ID wie im Menü des Bildschirms (meist 1). Getestet mit
  Philips BDL3215E und Keyspan USA-19H (Tripp Lite).
- **Ohne Netz:** Der Agent verbindet sich mit Backoff neu, der Kiosk zeigt die
  letzte Anzeige. Ohne Token und ohne Server steht auf dem Bildschirm "Keine
  Verbindung zum Server. Netzwerk prüfen."

### 5. Fehlersuche mit Agent

| Symptom | Lösung |
|---|---|
| `install.sh` meldet "Bookworm oder Trixie erwartet" | Falsches Image. Mit "Raspberry Pi OS (Legacy, Bookworm) Lite" neu schreiben |
| Auf Trixie startet der Kiosk nicht oder Power/Screenshot schlägt fehl | `journalctl -u stagedesk-kiosk -u stagedesk-agent -n 100` sichern; als Ausweg mit Bookworm Lite (Legacy) neu schreiben |
| `install.sh` meldet "Benutzer pi fehlt" | Im Imager den Benutzer `pi` anlegen und neu schreiben |
| Kein Kopplungscode auf dem Bildschirm | `systemctl status stagedesk-agent stagedesk-kiosk`, `journalctl -u stagedesk-agent -n 50`, Netz prüfen |
| Code abgelaufen | Der Agent zeigt von selbst einen neuen Code. Den neuen Code im Admin eingeben |
| Update schlug fehl | Protokoll im Admin lesen, dann `journalctl -u stagedesk-agent` |
| „Seriell (SICP)“: Bildschirm antwortet nicht | Kabel an RS232 IN? Monitor-ID im Menü prüfen; antwortet er mit NAK, spricht er eine andere SICP-Form |
| Selbst-Update kaputt | Nach 2 Minuten stellt `stagedesk-agent-rollback.timer` die alte Version her: `journalctl -u stagedesk-agent-rollback` |

---

## Ohne Agent (alt)

Die folgenden Abschnitte beschreiben die Einrichtung von Hand (Kiosk-Skript,
Power-Dienst, Cursor-Theme, Neustart-Timer). Sie gelten für Pis, die noch nicht
auf den Agent umgestellt sind. Ein späterer Lauf von `install.sh` schaltet diese
Dienste ab.

> Getestet auf Raspberry Pi OS **Bookworm/Trixie Lite (64-bit)** mit
> `cage` als Kiosk-Compositor und `chromium`.

---

## 0. Voraussetzungen

- Raspberry Pi (3/4/5) + Netzteil
- microSD-Karte **mind. 16 GB** (8 GB läuft beim Update voll, 4 GB reicht nicht)
- HDMI-Monitor/TV, der **eingeschaltet** ist (sonst findet `cage` keinen Ausgang)
- Die öffentliche Stagedesk-URL, z. B. `https://stagedesk.t410.de`
  - Aufgaben-Monitor: `…/aufgaben-monitor`
  - Allgemeine Anzeige: `…/signage?screen=<slug>&key=<key>` (alt `…/monitor?screen=…` geht weiter). Die fertige
    URL steht im Signage-Admin unter Bildschirme → Bildschirm → **Kiosk-URL**
    (Knopf „Kopieren"). Der Schlüssel gibt den Vertretungsplan frei; ohne ihn
    erscheint der Vertretungsplan nur als iframe wie bisher.
  - „Neu erzeugen" im Admin macht den alten Schlüssel ungültig, danach die
    neue URL in `kiosk.sh` eintragen.
  - Die alten Parameter `?bildschirm=` und `?profil=` funktionieren weiter.

---

## 1. SD-Karte mit dem Imager schreiben

1. **Raspberry Pi Imager** öffnen.
2. OS wählen: **Raspberry Pi OS Lite (64-bit)** (kein Desktop nötig).
3. Vor dem Schreiben auf das Zahnrad / „Einstellungen bearbeiten":
   - **Hostname**: z. B. `rpi-monitor-mensa`
   - **SSH aktivieren** (Passwort oder Public-Key)
   - **Benutzer**: `pi` + Passwort
   - **WLAN**: SSID + Passwort + Land `DE`
   - **Zeitzone**: `Europe/Berlin`
4. Karte schreiben, in den Pi stecken, Strom dran.

---

## 2. Erstes Login & System aktualisieren

```bash
ssh pi@rpi-monitor-mensa.local      # oder per IP, z. B. ssh pi@192.168.x.x
sudo apt update && sudo apt full-upgrade -y
```

> **Host-Key-Warnung nach Neu-Flashen?** Auf dem PC einmal
> `ssh-keygen -R <IP-oder-Hostname>` ausführen, dann neu verbinden.

### Kiosk-Pakete installieren

```bash
sudo apt install -y --no-install-recommends cage chromium x11-apps
```

- `cage` – minimaler Wayland-Kiosk-Compositor (zeigt genau eine Vollbild-App)
- `chromium` – der Browser. **Achtung:** Das Paket heißt `chromium`, **nicht**
  `chromium-browser` (sonst „no installation candidate").
- `x11-apps` – liefert `xcursorgen` (für das unsichtbare Cursor-Theme)

---

## 3. Kiosk-Startskript

```bash
nano /home/pi/kiosk.sh
```

```bash
#!/bin/bash
URL="https://stagedesk.t410.de/aufgaben-monitor"   # <-- eigene URL, für /signage die Kiosk-URL aus dem Admin

# Auf Netzwerk warten (max ~60s), damit Chromium nicht die Fehlerseite lädt
for i in $(seq 1 30); do
  curl -sf --max-time 3 "$URL" -o /dev/null && break
  sleep 2
done

# "Wiederherstellen?"-Bubble nach Stromausfall verhindern
PREF="$HOME/.config/chromium/Default/Preferences"
[ -f "$PREF" ] && sed -i 's/"exit_type":"[^"]*"/"exit_type":"Normal"/' "$PREF"

exec chromium \
  --kiosk "$URL" \
  --noerrdialogs \
  --disable-infobars \
  --disable-session-crashed-bubble \
  --disable-features=Translate \
  --no-first-run \
  --check-for-update-interval=31536000 \
  --ozone-platform=wayland \
  --start-fullscreen
```

Ausführbar machen:

```bash
chmod +x /home/pi/kiosk.sh
```

---

## 4. Autostart per systemd (inkl. Crash-Recovery)

Damit `cage` aus einem systemd-Service Zugriff auf Grafik und „Seat" bekommt,
sind drei Dinge nötig: passende Gruppen, kein konkurrierendes Login-Getty auf
tty1, und die korrekte TTY-Anbindung im Service.

### a) Benutzer in die nötigen Gruppen

```bash
sudo usermod -aG video,render,input,tty pi
```

> Eine `seat`-Gruppe gibt es auf Raspberry Pi OS nicht – die Seat-Verwaltung
> läuft über `logind`. Wenn `usermod` „group 'seat' does not exist" meldet,
> einfach ohne `seat` ausführen (wie oben).

### b) Login-Getty auf tty1 deaktivieren

```bash
sudo systemctl mask getty@tty1.service
```

### c) Service anlegen

```bash
sudo nano /etc/systemd/system/kiosk.service
```

```ini
[Unit]
Description=Stagedesk Kiosk
After=network-online.target systemd-user-sessions.service
Wants=network-online.target
Conflicts=getty@tty1.service

[Service]
User=pi
PAMName=login
TTYPath=/dev/tty1
StandardInput=tty
StandardOutput=journal
StandardError=journal
TTYReset=yes
TTYVHangup=yes
TTYVTDisallocate=yes
WorkingDirectory=/home/pi
Environment=XCURSOR_THEME=blank
Environment=XCURSOR_PATH=/home/pi/.icons
ExecStart=/usr/bin/cage -s -- /home/pi/kiosk.sh
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

### d) Aktivieren

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now kiosk.service
sudo systemctl status kiosk.service --no-pager
```

Auf dem **angeschlossenen Monitor** (nicht im SSH-Terminal) sollte jetzt
Stagedesk im Vollbild erscheinen.

> **Debug-Tipp:** `cage` schreibt seine echte Fehlermeldung nicht ins Journal.
> Zum Diagnostizieren die `ExecStart`-Zeile temporär ersetzen durch
> `ExecStart=/bin/sh -c 'exec /usr/bin/cage -s -- /home/pi/kiosk.sh 2>>/tmp/cage.log'`,
> dann `cat /tmp/cage.log` lesen. Typische Meldung
> „Failed to spawn client: Permission denied" = `kiosk.sh` ist nicht
> ausführbar (`chmod +x`).

---

## 5. Mauszeiger ausblenden

Auf einem Wand-Monitor stört der Mauszeiger in der Bildmitte. Zwei Maßnahmen
greifen zusammen – beide einbauen, dann ist er garantiert weg:

### a) Per CSS in der Stagedesk-App (bereits im Code)

Die öffentlichen Anzeigeseiten (`AufgabenMonitorPage`, `SignagePage`) setzen
beim Laden `* { cursor: none !important }`. Damit verschwindet Chromiums
eigener Cursor.

### b) Unsichtbares Cursor-Theme für `cage`

Das alte `cage 0.2.0` zeichnet einen eigenen Compositor-Cursor und lädt dafür
das **`default`**-Theme. Wir machen dieses Theme transparent.

```bash
# transparentes 16x16-PNG erzeugen
mkdir -p ~/.icons/blank/cursors
echo "iVBORw0KGgoAAAANSUhEUgAAABAAAAAQCAYAAAAf8/9hAAAAE0lEQVR4nGNgGAWjYBSMAgYwAAAEEAABsax5zAAAAABJRU5ErkJggg==" | base64 -d > /tmp/blank.png

# in einen Cursor umwandeln
echo "16 0 0 /tmp/blank.png" > /tmp/blank.cursor
xcursorgen /tmp/blank.cursor ~/.icons/blank/cursors/left_ptr
printf '[Icon Theme]\nName=blank\n' > ~/.icons/blank/index.theme

# als "default"-Theme spiegeln (das nimmt cage zwingend) + viele Cursor-Namen
mkdir -p ~/.icons/default/cursors
cp ~/.icons/blank/cursors/left_ptr ~/.icons/default/cursors/left_ptr
printf '[Icon Theme]\nName=default\n' > ~/.icons/default/index.theme
cd ~/.icons/default/cursors
for n in default arrow top_left_arrow left_ptr_watch watch hand1 hand2 hand \
         pointer pointing_hand xterm text ibeam crosshair cross fleur move \
         all-scroll grabbing closedhand openhand col-resize row-resize \
         sb_h_double_arrow sb_v_double_arrow question_arrow help; do
  ln -sf left_ptr "$n"
done
```

Neu starten und prüfen:

```bash
sudo systemctl restart kiosk.service
```

Der Zeiger ist jetzt verschwunden.

> `unclutter` funktioniert hier **nicht** – das ist X11-only, unter
> Wayland/`cage` wirkungslos.

---

## 5a. Größe / Zoom auf großen & 4K-Fernsehern

Auf einem **4K-Fernseher** rendert Chromium mit echten 3840 Pixeln → alles
wird winzig. `cage 0.2.0` kann die Anzeige **nicht skalieren**, und
`--force-device-scale-factor` verarbeitet das falsch (es zeigt dann nur das
obere linke Viertel und wird mit höherem Faktor immer kleiner).

**`/signage`: Skalierung im Admin.** Die Anzeige rechnet ihre Größe aus der
Bildschirmbreite (Basis 1920 px quer, 1080 px hoch) und füllt damit auch einen
4K-Schirm richtig. Feinjustiert wird im Signage-Admin unter Bildschirme →
Bildschirm → **Skalierung** (Automatisch oder 75 bis 200 %), dort auch die
**Ausrichtung** (Quer/Hoch). Die Änderung wirkt nach dem Speichern ohne Eingriff
am Pi. Die Kiosk-URL aus dem Admin enthält deshalb **kein** `zoom`.

**Notbehelf: URL-Parameter `?zoom=`.** Ein `zoom` in der URL ist ein fester
Faktor und **überstimmt** die Skalierung aus dem Admin. Nur nutzen, wenn das
Admin nicht reicht, und danach wieder entfernen:

```bash
URL="https://stagedesk.t410.de/signage?screen=mensa&key=<key>&zoom=2"
```

- `zoom=2` entspricht auf 4K etwa der Full-HD-Größe
- wirkt nach `sudo systemctl restart kiosk.service`
- `…/aufgaben-monitor` hat keine Admin-Skalierung, dort bleibt `?zoom=2` der Weg für 4K

> **Alternativ** kannst du den Pi auch fest auf 1080p ausgeben lassen (dann
> ist alles normal groß ohne Zoom): in `/boot/firmware/cmdline.txt` (eine
> Zeile!) `video=HDMI-A-1:1920x1080@60` anhängen. Den 4K-Look verliert man
> dabei aber.

### Schwarze Balken oben/unten

Kommt meist vom **Fernseher selbst** (Overscan). Im TV-Menü die Bildgröße auf
1:1 stellen: Samsung „An Bildschirm anpassen", LG „Just Scan", Sony „Full",
Philips „Unscaled"/„1:1". Hilft das nicht, am Pi in `/boot/firmware/config.txt`
`disable_overscan=1` setzen und neu starten.

---

## 6. Bildschirm soll nie dunkel werden

```bash
sudo nano /boot/firmware/cmdline.txt
```

Das ist **eine einzige lange Zeile** – keinen Zeilenumbruch einfügen! Am Ende
ein Leerzeichen und anhängen:

```
consoleblank=0
```

---

## 7. Täglicher Neustart (hält den Browser frisch)

```bash
sudo crontab -e
```

Unten anfügen (Neustart jede Nacht um 4 Uhr):

```
0 4 * * * /sbin/shutdown -r now
```

---

## 8. Automatisches Neuladen bei WLAN-Aussetzern

```bash
nano /home/pi/netwatch.sh
```

```bash
#!/bin/bash
URL="https://stagedesk.t410.de/aufgaben-monitor"   # <-- eigene URL
STATE=/tmp/netwatch.offline
if curl -sf --max-time 5 "$URL" -o /dev/null; then
  if [ -f "$STATE" ]; then           # war offline -> jetzt online: neu laden
    rm -f "$STATE"
    systemctl restart kiosk.service
  fi
else
  touch "$STATE"                     # offline merken
fi
```

```bash
chmod +x /home/pi/netwatch.sh
sudo crontab -e
```

Zusätzliche Zeile (Prüfung jede Minute):

```
* * * * * /home/pi/netwatch.sh
```

---

## 9. (Optional) TV per HDMI-CEC an-/ausschalten

Stagedesk kann den Fernseher über den Signage-Admin bzw. per Zeitplan
ein-/ausschalten. Dafür läuft auf dem Pi ein kleiner WebSocket-Client
(`scripts/stagedesk-power.py`), der per HDMI-CEC schaltet.

> **Wichtig:** CEC muss am Fernseher aktiviert sein – heißt je nach Hersteller
> Anynet+ (Samsung), SimpLink (LG), Bravia Sync (Sony), EasyLink (Philips).

### Dateien auf den Pi kopieren

Auf dem **PC** (im Repo-Ordner):

```bash
scp scripts/stagedesk-power.py scripts/stagedesk-power.service pi@<IP>:~
```

### Auf dem Pi einrichten

```bash
# Abhängigkeiten
sudo apt install -y cec-utils python3-websocket

# Skript nach /opt/stagedesk
sudo mkdir -p /opt/stagedesk
sudo mv ~/stagedesk-power.py /opt/stagedesk/
sudo chown pi:pi /opt/stagedesk/stagedesk-power.py

# Logdatei (pi muss schreiben können)
sudo touch /var/log/stagedesk-power.log
sudo chown pi:pi /var/log/stagedesk-power.log

# Service
sudo mv ~/stagedesk-power.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now stagedesk-power.service
sudo systemctl status stagedesk-power.service --no-pager
```

> In `stagedesk-power.py` muss `WS_URL` zum Monitor passen, z. B.
> `wss://stagedesk.t410.de/ws/signage/pi/mensa/` (alt `/ws/monitor/pi/mensa/` geht weiter).

### CEC-Verbindung testen

```bash
echo "scan" | cec-client -s -d 1
```

Taucht der Fernseher in der Liste auf, funktioniert die Verbindung physisch.

---

## 9a. iiyama-Signage (LE5540UHS): Power per **Hybrid** SICP-Aus + CEC-Ein

Das iiyama **ProLite LE5540UHS-B1** (Android-Signage) hat zwei Eigenheiten:
- **CEC** kann das Panel **einschalten**, aber **nicht ausschalten** (Standby wird ignoriert).
- **SICP über LAN** kann **ausschalten**, aber **nicht einschalten** — im Standby
  schaltet das Display seinen Netzwerk-Port ab (auch WOL wacht es nicht auf).

Lösung: **beides kombinieren** → **AUS per SICP (LAN), AN per HDMI-CEC**. Beide
Verbindungen sind ohnehin da (Pi-HDMI → Display, Pi-`eth0` → Display-LAN).

### 1. Verkabelung

- **HDMI:** Pi → Display (hast du schon, für die Anzeige)
- **Ethernet:** Pi `eth0` ↔ Display-LAN-Port (direktes Kabel, kein Switch nötig, Auto-MDIX)

### 2. Display-OSD

- **Bild-OSD (HOME) → Erw. Einst.:** „RS232 routing" = **LAN→RS232**
- **Android-Menü** (wichtig, versteckt!): **HOME-Taste, dann `1668`** mit den Zahlentasten
  → öffnet die Android-Einstellungen. Dann:
  - **Network → Ethernet:** **Enable**, Connection Type **DHCP** (empfohlen) oder Static
  - **Signage Display → Server settings → SICP Network Port:** `5000`
- **Display danach neu starten** (Power aus/an) — der SICP-Dienst läuft erst nach
  einem Reboot sauber.

### 3. Pi-Netzwerk: `eth0` + DHCP-Server mit fester Zuordnung

Der Pi gibt dem Display per DHCP immer dieselbe IP (`192.168.100.2`) — dazu die
**MAC des Displays** (steht im Info-Menü, `HOME` → `77`) eintragen:

```bash
sudo nmcli con add type ethernet ifname eth0 con-name tv-link
sudo nmcli con modify tv-link ipv4.method shared ipv4.addresses 192.168.100.1/24 ipv4.never-default yes
echo "dhcp-host=AA:BB:CC:DD:EE:FF,192.168.100.2" | sudo tee /etc/NetworkManager/dnsmasq-shared.d/tv.conf
sudo nmcli con up tv-link
```

(`AA:BB:…` = MAC des Displays.) Alternativ am Display **Static IP** `192.168.100.2 / 255.255.255.0`
setzen und am Pi `ipv4.method manual ipv4.addresses 192.168.100.1/24`.

Erreichbarkeit prüfen (Android beantwortet **kein** Ping, aber ARP):

```bash
sudo arping -I eth0 -c3 192.168.100.2      # Reply = Display im Netz
```

### 4. Die Befehle

- **AUS (SICP, TCP 5000):** Frame `A6 <id> 00 00 00 <len> 01 <daten> <XOR>`,
  Power-Off = `A6 00 00 00 00 04 01 18 01 BA`
- **AN (HDMI-CEC):** `on 0` **und** `as` (Active Source / One Touch Play — das `as`
  ist der Trick, ohne das weckt CEC oft nicht):
  ```bash
  echo "on 0" | cec-client -s -d 1 ; sleep 1 ; echo "as" | cec-client -s -d 1
  ```
- **Status:** SICP-Port erreichbar = **an**, nicht erreichbar = **Standby**.

### 5. Power-Dienst (Hybrid-Skript)

`/opt/stagedesk/stagedesk-power.py` nutzt die Klasse `Display`:
`power_off()` → SICP über LAN, `power_on()` → `cec-client on 0` + `as`,
plus 60-s-Status-Heartbeat. Vorlage im Repo: **`scripts/stagedesk-power-hybrid.py`**
(oben `WS_URL`-Slug, `DISPLAY_IP`, `MONITOR_ID` anpassen). Installation wie in
Abschnitt 9 (nach `/opt/stagedesk/`, Service, `cec-utils` muss installiert sein).

```bash
sudo systemctl restart stagedesk-power.service
journalctl -u stagedesk-power.service -f     # "Power-Status: on/standby"
```

> **Merke:** SICP-Aus + CEC-Ein, weil das Panel jeweils nur eine Richtung kann.
> **Protokoll-Quelle:** iiyama „LExx40UHS RS232 & LAN Commands" · `dersimn/sicp_mqtt`.

---

## 9b. Normaler Monitor am Pi-HDMI: Power per **DDC/CI** (empfohlen)

Ein **ganz normaler Monitor ohne CEC** (direkt am Pi-HDMI) lässt sich am
saubersten per **DDC/CI** steuern: Der Pi sendet dem Monitor über die HDMI-
Datenleitung direkt einen Power-Befehl (wie der Ein/Aus-Knopf am Monitor).
Kiosk/cage laufen dabei **unberührt** weiter — kein Flackern.

> **Warum nicht einfach den Pi-HDMI-Ausgang per DPMS (`wlr-randr --off`)?**
> cage **reaktiviert** einen abgeschalteten Ausgang nach ~15 s von selbst
> (Hotplug beim Monitor-Standby) → der Monitor flackert an/aus. DDC/CI umgeht
> das komplett. (Die DPMS-Variante liegt als `scripts/stagedesk-power-hdmi.py`
> bei, ist aber nur Notlösung, wenn der Monitor kein DDC/CI kann.)

### 1. ddcutil einrichten & Monitor prüfen

```bash
sudo apt install -y ddcutil
sudo usermod -aG i2c pi                                   # DDC-Zugriff ohne sudo
echo i2c-dev | sudo tee /etc/modules-load.d/i2c-dev.conf  # Modul bei Boot laden
sudo modprobe i2c-dev
ddcutil detect            # Monitor muss auftauchen (Model, I2C bus)
ddcutil getvcp D6         # "Power mode" — wird der VCP-Code D6 unterstützt?
```

### 2. Schalten testen (Monitor geht wirklich aus/an)

```bash
ddcutil setvcp D6 04      # AUS  (04 = Off/DPMS off)
ddcutil setvcp D6 01      # AN
```

Geht der Monitor bei `04` aus **und** bei `01` wieder an, ist DDC/CI der Weg.
Weckt `01` den Monitor aus `04` nicht, stattdessen **`02` (Standby)** als
Aus-Wert nehmen (leichterer Schlaf, zuverlässiger beim Aufwecken).

### 3. Power-Dienst (DDC-Skript)

Vorlage im Repo: **`scripts/stagedesk-power-ddc.py`** (Klasse `DdcDisplay`):
`power_off()` → `ddcutil setvcp D6 04`, `power_on()` → `D6 01`, Status =
gewünschter Zustand, plus 60-s-Heartbeat. Oben anpassen:

```python
WS_URL  = "wss://stagedesk.t410.de/ws/signage/pi/<SLUG>/"
VAL_OFF = "04"      # ggf. "02" (Standby), falls Aufwecken zickt
```

Installation wie in Abschnitt 9 (nach `/opt/stagedesk/`, Service). Der Dienst
läuft als User `pi` (in Gruppe `i2c`) und braucht kein sudo.

```bash
sudo systemctl restart stagedesk-power.service
journalctl -u stagedesk-power.service -f     # "DDC/CI → Monitor AUS/AN"
```

> **Wann welche Variante?**  Abschnitt 9 = CEC (TV per HDMI) · 9a = iiyama-Signage
> (SICP+CEC) · 9b = normaler Monitor ohne CEC (DDC/CI; DPMS nur als Notlösung).

---

## 10. Endabnahme

```bash
sudo reboot
```

Nach dem Boot muss **ohne jede Eingabe** der Stagedesk-Monitor im Vollbild
erscheinen – kein Desktop, kein Login, kein Mauszeiger.

**Stromausfall-Test:** Stecker ziehen, wieder rein → der Pi muss von selbst
wieder zur Anzeige hochfahren.

---

## 11. WLAN nachträglich ändern (auch WPA2-Enterprise)

Raspberry Pi OS nutzt **NetworkManager** → am einfachsten mit `nmcli`.

**Normales WLAN (nur Passwort):**

```bash
sudo nmcli device wifi connect "SSID" password "WLAN-PASSWORT"
```

**WPA2-Enterprise (Benutzername + Passwort, z. B. Schul-/Uni-WLAN, PEAP):**

```bash
sudo nmcli connection add type wifi con-name "SchulWLAN" ifname wlan0 ssid "SSID" -- \
  wifi-sec.key-mgmt wpa-eap \
  802-1x.eap peap \
  802-1x.phase2-auth mschapv2 \
  802-1x.identity "BENUTZERNAME" \
  802-1x.password "PASSWORT"
sudo nmcli connection up "SchulWLAN"
```

Bei Zertifikatsfehlern (Validierung deaktivieren – weniger sicher, aber oft nötig):

```bash
sudo nmcli connection modify "SchulWLAN" 802-1x.phase1-peapver 0 802-1x.system-ca-certs no
sudo nmcli connection up "SchulWLAN"
```

Manche Netze brauchen eine anonyme Identität bzw. einen anderen EAP-Typ:

```bash
sudo nmcli connection modify "SchulWLAN" 802-1x.anonymous-identity "anonymous@DOMAIN"
# z. B. TTLS statt PEAP:  802-1x.eap ttls  802-1x.phase2-auth pap
```

**Gespeicherte Verbindungen verwalten:**

```bash
nmcli connection show                      # alle anzeigen
sudo nmcli connection delete "ALTER_NAME"  # altes WLAN löschen
```

### Wechsel in ein WLAN mit Proxy (z. B. kath-edu)

Manche Netze lassen nur über einen Web-Proxy ins Internet (kath-edu: `http://webcache:3128`).
Der Agent kann das ab Version 1.10.0. Reihenfolge, damit kein Pi unerreichbar wird:

1. Server deployen (Migration `signage` 0059) und warten, bis alle Pis Agent 1.10.0 melden
   (Bildschirm-Detail, Gerätebox; das Selbst-Update kommt mit dem nächsten Hello).
2. Im Admin unter Bildschirm › **Netzwerk** „Proxy“ wählen und `http://webcache:3128` eintragen,
   speichern. Der Pi nutzt den Proxy nur, solange er antwortet: im alten Netz geht er weiter direkt
   raus. Unter dem Feld steht, ob er gerade über den Proxy geht.
3. Auf dem Pi (per SSH) das neue WLAN anlegen und umschalten. Der Wechsel läuft als eigener Dienst
   weiter, wenn SSH abbricht: nach 2 Minuten prüft der Pi über den Proxy, ob er den Server erreicht.
   Klappt das, nimmt er das alte WLAN nicht mehr automatisch; sonst geht er zurück ins alte WLAN.
   Geprüft wird der Server, mit dem der Agent verbunden ist (`server` in `/etc/stagedesk-agent/config.json`).
   `ALTER_NAME` ist der Name aus `nmcli connection show`.

```bash
nmcli connection show
sudo nmcli connection add type wifi con-name kath-edu ifname wlan0 ssid "kath-edu" \
  wifi-sec.key-mgmt wpa-psk wifi-sec.psk "WLAN-PASSWORT" connection.autoconnect-priority 10
sudo systemd-run --unit=wifi-switch bash -c 'nmcli connection up kath-edu; sleep 120;
  server=$(python3 -c "import json; print(json.load(open(\"/etc/stagedesk-agent/config.json\"))[\"server\"].rstrip(\"/\"))");
  if curl -sf --max-time 20 -x http://webcache:3128 "$server/api/signage/agent/version" -o /dev/null;
  then nmcli connection modify "ALTER_NAME" connection.autoconnect no; echo "kath-edu ok, keeping it";
  else nmcli connection up "ALTER_NAME"; echo "server not reachable via proxy, back on the old network"; fi'
```

   SSH bricht dabei ab. Nach etwa 3 Minuten im Admin nachsehen: Bildschirm online und unter
   Netzwerk „Gerade über den Proxy“. Ist er wieder im alten WLAN, zeigt `journalctl -u wifi-switch`
   das Ergebnis. Das WLAN-Passwort gehört nur auf den Pi, nicht in Dateien im Repo.

Was über den Proxy läuft: Verbindung zum Server (WebSocket), Kopplung, Screenshots, Agent-Updates,
`apt`-Updates und Chromium (über `http://127.0.0.1:8765/proxy.pac`, Proxy zuerst, sonst direkt).
Ab Agent 1.11.0 auch alles, was du von Hand startest: `apt`, `curl`, `wget`, auch mit `sudo`. Die
Shell prüft beim Login, ob der Proxy antwortet; nach einem Netzwechsel neu einloggen.
Bricht der Proxy HTTPS auf (eigenes Zertifikat), scheitern die Verbindungen; dann muss dessen
Zertifikat auf den Pi. Die Uhrzeit holt der Pi per NTP, nicht über den Proxy: ist NTP gesperrt,
geht die Uhr falsch und HTTPS scheitert ebenfalls (`timedatectl` zeigt „System clock synchronized“).

Neu-Installation in so einem Netz:

```bash
curl -fsSL -x http://webcache:3128 https://stagedesk.t410.de/api/signage/agent/install.sh | sudo STAGEDESK_PROXY=http://webcache:3128 bash
```

### Neue IP nach dem Netzwechsel finden

SSH bricht beim Wechsel ab und die alte IP gilt nicht mehr. Am einfachsten
über den **Hostnamen** verbinden (unabhängig von der IP, per mDNS):

```bash
ssh pi@rpi-monitor-mensa.local
```

Geht das nicht, im Router unter „DHCP-Clients" nachsehen oder vom PC scannen
(eigenes Subnetz via `ip route | grep default` ermitteln):

```bash
nmap -sn 192.168.1.0/24 | grep -i -B2 raspberry
```

---

## Schnelle Fehlersuche

| Symptom | Ursache / Lösung |
|---|---|
| `chromium: no installation candidate` | Paket heißt `chromium`, nicht `chromium-browser` |
| `No space left on device` beim Install | Karte zu klein/voll → `df -h /`, ggf. `sudo raspi-config nonint do_expand_rootfs`, mind. 16 GB nutzen |
| Service-Crashloop, `libseat … Permission denied` | Gruppen fehlen (`video,render,input,tty`) bzw. getty@tty1 nicht maskiert |
| Schwarzer Bildschirm, `Failed to spawn client: Permission denied` | `chmod +x /home/pi/kiosk.sh` |
| Mauszeiger sichtbar | `default`-Cursor-Theme blank machen (Abschnitt 5b) + Service neu starten |
| Seite hängt nach WLAN-Ausfall | `netwatch.sh` (Abschnitt 8) |
| Alles winzig oder zu groß | `/signage`: Skalierung im Admin einstellen und `?zoom=` aus der URL entfernen (Abschnitt 5a); Aufgaben-Monitor: `?zoom=2`. **Nicht** `--force-device-scale-factor` |
| Vertretungsplan nur als iframe | Kiosk-URL ohne oder mit veraltetem `key` → URL aus dem Admin neu eintragen |
| Neue IP nach WLAN-Wechsel unbekannt | über `pi@<hostname>.local` verbinden (Abschnitt 11) |
| CEC schaltet TV **ein** aber nicht **aus** | Panel unterstützt CEC-Standby nicht → LAN→RS232 / SICP nutzen (Abschnitt 9a) |
| `cec-client` → `errno=16` (busy) | `stagedesk-power.service` belegt `/dev/cec0` → vorher `sudo systemctl stop stagedesk-power.service` |
| Host-Key-Warnung nach Neu-Flashen | auf dem PC `ssh-keygen -R <IP>` |

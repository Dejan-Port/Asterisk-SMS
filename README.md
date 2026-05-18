# Asterisk SMS Panel

Web panel za slanje i prijem SMS poruka putem Asterisk AMI interfejsa i `chan_dongle` GSM modema.

![Python](https://img.shields.io/badge/Python-3.6+-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Platform](https://img.shields.io/badge/platform-Linux-lightgrey)

---

## Sadržaj

- [Pregled](#pregled)
- [Arhitektura](#arhitektura)
- [Zahtevi](#zahtevi)
- [Instalacija](#instalacija)
- [Podešavanje Asterisk-a](#podešavanje-asterisk-a)
- [Podešavanje SSH pristupa](#podešavanje-ssh-pristupa)
- [config.ini](#configini)
- [Upravljanje servisom](#upravljanje-servisom)
- [Web panel](#web-panel)
- [API referenca](#api-referenca)
- [Bezbednost](#bezbednost)
- [Struktura projekta](#struktura-projekta)

---

## Screenshot

![Asterisk SMS Panel](screenshot.png)

---

## Pregled

`server.py` je jedna Python datoteka koja:

- servira web panel na podešenom HTTP portu (default: 7000)
- šalje SMS poruke kroz Asterisk AMI `Command` akciju (`dongle sms`)
- čita primljene poruke sa Asterisk servera putem SSH iz `sms.txt` log fajla
- čita konfiguraciju iz `config.ini` koji se kreira automatski pri prvom pokretanju
- instalira se kao `systemd` servis jednom komandom

**Nula eksternih zavisnosti** — koristi isključivo Python 3 standardnu biblioteku.

---

## Arhitektura

```
┌─────────────────────────────────────────────────────────┐
│  Browser  (192.168.x.x)                                 │
└────────────────────┬────────────────────────────────────┘
                     │ HTTP :7000
┌────────────────────▼────────────────────────────────────┐
│  server.py  (192.168.x.235)                             │
│                                                         │
│  ┌─────────────────┐   ┌──────────────────────────────┐ │
│  │  HTTP Server    │   │  AMI klijent (TCP)           │ │
│  │  ThreadingMixIn │   │  port 5038                   │ │
│  └────────┬────────┘   └──────────────┬───────────────┘ │
│           │                           │                 │
│  ┌────────▼────────┐   ┌──────────────▼───────────────┐ │
│  │  SMS log watcher│   │  AMI event listener          │ │
│  │  SSH polling    │   │  (dolazni eventi)            │ │
│  │  svakih 30s     │   │  persistent konekcija        │ │
│  └────────┬────────┘   └──────────────────────────────┘ │
└───────────┼─────────────────────────────────────────────┘
            │ SSH (key auth)
┌───────────▼─────────────────────────────────────────────┐
│  Asterisk server  (192.168.x.245)                       │
│                                                         │
│  AMI  :5038  ──►  chan_dongle  ──►  GSM modem (slanje)  │
│  /var/log/asterisk/sms.txt     (prijem — čita se via SSH│
└─────────────────────────────────────────────────────────┘
```

**Dve pozadinske niti:**
- `ami-events` — drži stalnu AMI konekciju i osluškuje `MessageReceived` evente
- `sms-watcher` — svakih 30 sekundi čita `sms.txt` putem SSH i osvežava inbox

---

## Zahtevi

| Komponenta | Minimum |
|-----------|---------|
| Python | 3.6+ |
| Asterisk | 13+ |
| chan_dongle | bilo koja verzija |
| GSM modem | Huawei E1xx/E3xx ili kompatibilan |
| SSH pristup | key autentifikacija (bez lozinke) |

---

## Instalacija

### Automatska (preporučeno)

```bash
git clone https://github.com/YOUR_USERNAME/asterisk-sms-panel.git
cd asterisk-sms-panel
sudo bash install.sh
```

Skripta `install.sh`:
1. Proverava root privilegije
2. Detektuje OS i instalira Python3 ako ga nema (`apt` / `yum` / `dnf`)
3. Kopira `server.py` u `/opt/sms-ami/`
4. Pri prvom pokretanju kreira `config.ini` sa default vrednostima i zaustavlja se
5. Nakon podešavanja `config.ini` — pri ponovnom pokretanju instalira systemd servis i startuje ga
6. Automatski oslobađa port ako je zauzet

### Tok automatske instalacije (install.sh)

`install.sh` prolazi kroz sledeće korake:

1. **Provera privilegija** — mora se pokrenuti sa `sudo`
2. **Detekcija OS-a** — čita `/etc/os-release`
3. **Python3** — proverava da li postoji; ako ne, instalira putem `apt` / `yum` / `dnf`; proverava minimalnu verziju (3.6+)
4. **Kopiranje fajlova** — `server.py` ide u `/opt/sms-ami/`
5. **Prvo pokretanje** — `server.py` kreira `config.ini` sa default vrednostima i izlazi; skripta prikazuje upozorenje da treba podesiti kredencijale
6. **Validacija** — proverava da li `secret` u `config.ini` još uvek ima default vrednost i upozorava korisnika
7. **systemd unit** — kreira `/etc/systemd/system/sms-ami.service` sa `TimeoutStopSec=5` i `KillMode=mixed`
8. **Oslobađanje porta** — ako je HTTP port zauzet, ubija proces (`lsof` + `kill -9`)
9. **Pokretanje servisa** — `systemctl enable` + `systemctl start`
10. **Izveštaj** — prikazuje URL panela i komande za upravljanje

```
$ sudo bash install.sh

[INFO] Asterisk SMS Panel — instalacija
────────────────────────────────────────
[INFO] OS: Debian GNU/Linux 12
[INFO] Python3 već instaliran: Python 3.11.2
[INFO] Kreiranje direktorijuma: /opt/sms-ami
[INFO] Kopiranje server.py u /opt/sms-ami...
[WARN] Podesi kredencijale u: /opt/sms-ami/config.ini
[WARN] Pa ponovo pokreni instalaciju: sudo bash install.sh

$ nano /opt/sms-ami/config.ini

$ sudo bash install.sh

[INFO] config.ini pronađen: /opt/sms-ami/config.ini
[INFO] Kreiranje systemd servisa: sms-ami
[INFO] Učitavanje systemd konfiguracije...
[INFO] Aktiviranje servisa...
[INFO] Pokretanje servisa...

━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
  Instalacija uspešna!
  Panel: http://192.168.1.235:7000
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
```

### Ručna instalacija

```bash
# Kopiranje fajlova
sudo mkdir -p /opt/sms-ami
sudo cp server.py /opt/sms-ami/
sudo cp config.ini.example /opt/sms-ami/config.ini

# Podesi config.ini
sudo nano /opt/sms-ami/config.ini

# Instalacija systemd servisa
sudo python3 /opt/sms-ami/server.py --install
```

---

## Podešavanje Asterisk-a

### AMI korisnik

U `/etc/asterisk/manager.conf` dodaj novog korisnika ili izmeni postojećeg:

```ini
[smsuser]
secret = tvoja_lozinka
deny = 0.0.0.0/0.0.0.0
permit = 127.0.0.1/255.255.255.0
permit = 192.168.1.0/255.255.255.0
read = system,call,all
write = system,call,all,message
```

Reload AMI:
```bash
sudo -u asterisk asterisk -rx "manager reload"
```

### SMS log (extensions_custom.conf)

U `/etc/asterisk/extensions_custom.conf` dodaj:

```
[dongle_incoming]
exten => sms,1,Verbose(SMS od ${CALLERID(num)}: ${BASE64_DECODE(${SMS_BASE64})})
exten => sms,n,System(echo '${STRFTIME(${EPOCH},,%Y-%m-%d %H:%M:%S)} - ${DONGLENAME} - ${CALLERID(num)}: ${BASE64_DECODE(${SMS_BASE64})}' >> /var/log/asterisk/sms.txt)
exten => sms,n,Hangup()
```

Ovaj kontekst mora odgovarati `context` vrednosti u `dongle.conf`:

```ini
; /etc/asterisk/dongle.conf
[general]
interval=15

[PortMobilni]
audio=/dev/ttyUSB1
data=/dev/ttyUSB2
context=dongle_incoming
group=0
```

Reload dialplana:
```bash
sudo -u asterisk asterisk -rx "dialplan reload"
```

Proveri da li je modem aktivan:
```bash
sudo -u asterisk asterisk -rx "dongle show devices"
```

---

## Podešavanje SSH pristupa

`server.py` čita `sms.txt` sa Asterisk servera putem SSH. Konekcija mora raditi bez lozinke (key autentifikacija).

### Generisanje SSH ključa

Na mašini gde radi `server.py`:

```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_asterisk
```

### Kopiranje javnog ključa na Asterisk server

```bash
ssh-copy-id -i ~/.ssh/id_asterisk.pub -p 22 korisnik@192.168.1.100
```

### Test

```bash
ssh -i ~/.ssh/id_asterisk -p 22 korisnik@192.168.1.100 "tail -5 /var/log/asterisk/sms.txt"
```

Mora raditi bez unosa lozinke.

---

## config.ini

`config.ini` se čuva u `/opt/sms-ami/config.ini` i **ne commituje se na GitHub** (u `.gitignore`).

```ini
[ami]
host = 192.168.1.100       ; IP adresa Asterisk servera
port = 5038                ; AMI port (default: 5038)
user = smsuser             ; AMI korisničko ime
secret = tvoja_lozinka     ; AMI lozinka
modem = PortMobilni        ; Naziv GSM modema iz dongle.conf

[http]
port = 7000                ; Port web panela

[ssh]
host = 192.168.1.100       ; IP adresa Asterisk servera
port = 22                  ; SSH port
user = asterisk            ; SSH korisnik
key = /home/asterisk/.ssh/id_asterisk   ; Putanja do privatnog SSH ključa
sms_log = /var/log/asterisk/sms.txt     ; Putanja do SMS log fajla
```

Konfiguracija se može menjati i kroz web panel (AMI podešavanja) — servis se automatski restartuje.

---

## Upravljanje servisom

```bash
# Status
sudo systemctl status sms-ami

# Pokretanje / zaustavljanje / restart
sudo systemctl start sms-ami
sudo systemctl stop sms-ami
sudo systemctl restart sms-ami

# Logovi u realnom vremenu
journalctl -u sms-ami -f

# Poslednjih 50 linija logova
journalctl -u sms-ami -n 50 --no-pager

# Onemogući auto-start
sudo systemctl disable sms-ami
```

---

## Web panel

Panel je dostupan na `http://IP_SERVERA:7000`.

### Slanje SMS-a

- **Kanal / trunk** — naziv kanala u Asterisk formatu (npr. `PJSIP/trunk-sms`)
- **Broj primaoca** — lokalni format (`0601234567`) ili međunarodni (`+381601234567`)
- **Poruka** — maksimalno 160 znakova, progress bar pokazuje popunjenost

Lokalni brojevi se automatski konvertuju: `06x` → `+3816x`

### Inbox

- Prikazuje sve poruke iz `sms.txt` (najnovije prve)
- Automatski se osvežava svakih 12 sekundi
- Klik na poruku — broj pošiljaoca se automatski upisuje u formu za slanje (reply)
- Odlazne poruke se prikazuju odmah nakon slanja

### AMI podešavanja

Klik na **AMI podešavanja** u donjem levom uglu otvara formu sa svim vrednostima iz `config.ini`. Nakon čuvanja servis se automatski restartuje za 3 sekunde.

---

## API referenca

### GET /api/ami/ping

Vraća status AMI konekcije.

```json
{ "ok": true }
```

### GET /api/sms/inbox

Vraća listu primljenih poruka.

```json
{
  "messages": [
    {
      "dir": "in",
      "from": "+381601234567",
      "to": "PortMobilni",
      "body": "Tekst poruke",
      "ts": "2026-05-18 10:30:00"
    }
  ]
}
```

### POST /api/sms/send

Šalje SMS poruku.

**Request:**
```json
{
  "number": "0601234567",
  "message": "Tekst poruke"
}
```

**Response (uspeh):**
```json
{ "ok": true }
```

**Response (greška):**
```json
{ "ok": false, "error": "Opis greške" }
```

### GET /api/config/get

Vraća trenutnu konfiguraciju (bez lozinke).

### POST /api/config/save

Čuva novu konfiguraciju i restartuje servis.

**Request:**
```json
{
  "ami_host": "192.168.1.100",
  "ami_port": 5038,
  "ami_user": "smsuser",
  "ami_secret": "lozinka",
  "gsm_modem": "PortMobilni",
  "sms_log": "/var/log/asterisk/sms.txt"
}
```

### GET /api/status

```json
{
  "ok": true,
  "ami_connected": true,
  "inbox_count": 124
}
```

---

## Bezbednost

- Panel prihvata zahteve **samo sa lokalne mreže** (`192.168.x.x`, `10.x.x.x`, `172.16-31.x.x`, `127.0.0.1`) — svaki zahtev sa spoljne adrese dobija `403 Forbidden`
- Preporučuje se da port 7000 **ne bude otvoren na ruteru**
- `config.ini` sa kredencijalima je u `.gitignore` i ne sme da se commituje
- SSH konekcija koristi key autentifikaciju bez lozinke

---

## Struktura projekta

```
asterisk-sms-panel/
├── server.py            # Glavni fajl — HTTP server, AMI klijent, SSH čitač
├── config.ini.example   # Primer konfiguracije (bez kredencijala)
├── install.sh           # Instalaciona skripta
├── .gitignore           # Ignoriše config.ini
└── README.md
```

---

## Licenca

MIT


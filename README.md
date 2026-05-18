# asterisk-sms-panel

Web panel za slanje i prijem SMS poruka putem Asterisk AMI i `chan_dongle` GSM modema.

![Python](https://img.shields.io/badge/Python-3.8+-blue)
![License](https://img.shields.io/badge/license-MIT-green)
![Platform](https://img.shields.io/badge/platform-Linux-lightgrey)

## Šta radi

- **Šalje SMS** poruke putem GSM modema (`chan_dongle`) kroz Asterisk AMI
- **Prikazuje inbox** — čita primljene poruke iz `/var/log/asterisk/sms.txt`
- **Reply** — klik na poruku u inboxu popunjava formu za odgovor
- **AMI podešavanja** — host, port, korisnik, lozinka, modem i putanja do sms.txt se menjaju direktno kroz web panel
- **Systemd servis** — jedna komanda za instalaciju kao sistemski servis
- **Zaštita pristupa** — panel dostupan samo sa lokalne mreže (192.168.x.x, 10.x.x.x)
- **Nula zavisnosti** — samo Python 3 standardna biblioteka

## Arhitektura

```
Browser → HTTP :7000 → server.py → TCP :5038 → Asterisk AMI → chan_dongle → GSM modem
                                  → SSH → /var/log/asterisk/sms.txt (inbox)
```

## Zahtevi

- Python 3.8+
- Asterisk sa `chan_dongle` modulom
- GSM modem podešen u `dongle.conf`
- SSH pristup Asterisk serveru (bez lozinke — SSH key)
- `sms.txt` log u `extensions_custom.conf`:

```
[dongle_incoming]
exten => sms,1,Verbose(SMS od ${CALLERID(num)}: ${BASE64_DECODE(${SMS_BASE64})})
exten => sms,n,System(echo '${STRFTIME(${EPOCH},,%Y-%m-%d %H:%M:%S)} - ${DONGLENAME} - ${CALLERID(num)}: ${BASE64_DECODE(${SMS_BASE64})}' >> /var/log/asterisk/sms.txt)
exten => sms,n,Hangup()
```

## Instalacija

### 1. Podesi SSH key (ako nije već podešen)

```bash
ssh-keygen -t ed25519 -N "" -f ~/.ssh/id_asterisk
ssh-copy-id -i ~/.ssh/id_asterisk.pub -p 22 user@192.168.1.100
```

### 2. Preuzmi i podesi

```bash
mkdir -p /opt/sms-ami
cd /opt/sms-ami
wget https://raw.githubusercontent.com/YOUR_USERNAME/asterisk-sms-panel/main/server.py
```

Otvori `server.py` i podesi konfiguraciju:

```python
AMI_HOST   = "192.168.1.100"   # IP Asterisk servera
AMI_PORT   = 5038
AMI_USER   = "admin"           # AMI korisnik
AMI_SECRET = "your_secret"     # AMI lozinka
GSM_MODEM  = "PortMobilni"     # Naziv dongle uređaja iz dongle.conf
HTTP_PORT  = 7000

SSH_HOST   = "192.168.1.100"   # IP Asterisk servera
SSH_PORT   = 22                # SSH port
SSH_USER   = "your_user"       # SSH korisnik
SSH_KEY    = "/home/user/.ssh/id_asterisk"
SMS_LOG    = "/var/log/asterisk/sms.txt"
```

### 3. Instaliraj kao systemd servis

```bash
sudo python3 /opt/sms-ami/server.py --install
```

### 4. Otvori panel

```
http://localhost:7000
```

ili sa bilo kog računara u lokalnoj mreži:

```
http://192.168.1.X:7000
```

## AMI podešavanja u FreePBX / Asterisk

U `manager.conf` dodaj korisnika:

```ini
[admin]
secret = your_secret
deny = 0.0.0.0/0.0.0.0
permit = 127.0.0.1/255.255.255.0
permit = 192.168.1.0/255.255.255.0
read = system,call,all
write = system,call,all,message
```

## Upravljanje servisom

```bash
sudo systemctl start sms-ami
sudo systemctl stop sms-ami
sudo systemctl restart sms-ami
sudo systemctl status sms-ami

# Logovi
journalctl -u sms-ami -f
```

## API rute

| Metod | Ruta | Opis |
|-------|------|------|
| GET | `/` | Web panel |
| GET | `/api/ami/ping` | Status AMI konekcije |
| GET | `/api/sms/inbox` | Lista primljenih poruka |
| POST | `/api/sms/send` | Slanje SMS-a |
| GET | `/api/config/get` | Trenutna konfiguracija |
| POST | `/api/config/save` | Čuvanje konfiguracije |

### POST /api/sms/send

```json
{
  "number": "0601234567",
  "message": "Tekst poruke (max 160 znakova)"
}
```

## Licenca

MIT

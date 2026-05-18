#!/usr/bin/env python3
"""
Asterisk AMI SMS Server
Pokreni: python3 server.py
Web panel: http://localhost:7000
Instalacija systemd servisa: sudo python3 server.py --install
"""

import json
import os
import sys
import signal
import logging
import socket
import subprocess
import threading
import time
import configparser
from datetime import datetime
from http.server import HTTPServer, BaseHTTPRequestHandler
from socketserver import ThreadingMixIn
from urllib.parse import urlparse

# ── Konfiguracija ─────────────────────────────────────────────────────────────
CONFIG_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.ini")

CONFIG_DEFAULTS = {
    "ami": {
        "host":   "192.168.1.100",
        "port":   "5038",
        "user":   "admin",
        "secret": "your_ami_secret",
        "modem":  "PortMobilni",
    },
    "http": {
        "port":   "7000",
    },
    "ssh": {
        "host":   "192.168.1.100",
        "port":   "22",
        "user":   "asterisk",
        "key":    "/home/asterisk/.ssh/id_rsa",
        "sms_log": "/var/log/asterisk/sms.txt",
    }
}

def load_config():
    cfg = configparser.ConfigParser()
    if not os.path.exists(CONFIG_FILE):
        for section, values in CONFIG_DEFAULTS.items():
            cfg[section] = values
        with open(CONFIG_FILE, "w") as f:
            cfg.write(f)
        print(f"[INFO] Kreiran config.ini: {CONFIG_FILE}")
        print("[INFO] Podesi kredencijale u config.ini pa ponovo pokreni server.")
        sys.exit(0)
    cfg.read(CONFIG_FILE)
    return cfg

def save_config(data):
    cfg = configparser.ConfigParser()
    cfg.read(CONFIG_FILE)
    if "ami_host"   in data: cfg["ami"]["host"]        = str(data["ami_host"])
    if "ami_port"   in data: cfg["ami"]["port"]        = str(data["ami_port"])
    if "ami_user"   in data: cfg["ami"]["user"]        = str(data["ami_user"])
    if "ami_secret" in data: cfg["ami"]["secret"]      = str(data["ami_secret"])
    if "gsm_modem"  in data: cfg["ami"]["modem"]       = str(data["gsm_modem"])
    if "http_port"  in data: cfg["http"]["port"]       = str(data["http_port"])
    if "ssh_host"   in data: cfg["ssh"]["host"]        = str(data["ssh_host"])
    if "ssh_port"   in data: cfg["ssh"]["port"]        = str(data["ssh_port"])
    if "ssh_user"   in data: cfg["ssh"]["user"]        = str(data["ssh_user"])
    if "ssh_key"    in data: cfg["ssh"]["key"]         = str(data["ssh_key"])
    if "sms_log"    in data: cfg["ssh"]["sms_log"]     = str(data["sms_log"])
    with open(CONFIG_FILE, "w") as f:
        cfg.write(f)

_cfg = load_config()
AMI_HOST   = _cfg["ami"]["host"]
AMI_PORT   = int(_cfg["ami"]["port"])
AMI_USER   = _cfg["ami"]["user"]
AMI_SECRET = _cfg["ami"]["secret"]
GSM_MODEM  = _cfg["ami"]["modem"]
HTTP_PORT  = int(_cfg["http"]["port"])
SSH_HOST   = _cfg["ssh"]["host"]
SSH_PORT   = int(_cfg["ssh"]["port"])
SSH_USER   = _cfg["ssh"]["user"]
SSH_KEY    = _cfg["ssh"]["key"]
SMS_LOG    = _cfg["ssh"]["sms_log"]
# ─────────────────────────────────────────────────────────────────────────────

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S"
)
log = logging.getLogger("sms-ami")

inbox = []          # Lista primljenih poruka
ami_connected = False
ami_lock = threading.Lock()
sms_last_line = 0   # Poslednja pročitana linija iz sms.txt


# ══════════════════════════════════════════════════════════════════════════════
#  SSH čitanje sms.txt sa FreePBX servera
# ══════════════════════════════════════════════════════════════════════════════

def ssh_read_sms_log(last_n=200):
    """
    Čita sms.txt sa FreePBX servera putem SSH.
    Format linije: 2026-05-17 21:46:16 - PortMobilni - +381654426561: Tekst poruke
    """
    try:
        result = subprocess.run(
            [
                "ssh",
                "-i", SSH_KEY,
                "-p", str(SSH_PORT),
                "-o", "StrictHostKeyChecking=no",
                "-o", "BatchMode=yes",
                "-o", "ConnectTimeout=5",
                f"{SSH_USER}@{SSH_HOST}",
                f"tail -n {last_n} {SMS_LOG}"
            ],
            capture_output=True, text=True, timeout=10
        )
        if result.returncode != 0:
            log.warning(f"SSH sms.txt greška: {result.stderr.strip()}")
            return []
        return parse_sms_log(result.stdout)
    except Exception as e:
        log.warning(f"SSH sms.txt izuzetak: {e}")
        return []


def parse_sms_log(raw):
    """
    Parsira linije iz sms.txt u listu dict objekata.
    Format: 2026-05-17 21:46:16 - PortMobilni - +381654426561: Tekst poruke
    """
    entries = []
    for line in raw.strip().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            parts = line.split(" - ", 2)
            if len(parts) < 3:
                continue
            ts   = parts[0].strip()
            rest = parts[2].strip()
            if ": " in rest:
                caller, _, body = rest.partition(": ")
            else:
                caller = "Nepoznat"
                body   = rest
            entries.append({
                "dir":  "in",
                "from": caller.strip(),
                "to":   GSM_MODEM,
                "body": body.strip(),
                "ts":   ts
            })
        except Exception:
            continue
    return list(reversed(entries))  # Najnovije prvo


def sms_log_watcher():
    """
    Pozadinski thread koji svakih 30s proverava nove SMS poruke u sms.txt.
    """
    log.info("SMS log watcher pokrenut")
    while True:
        try:
            entries = ssh_read_sms_log(last_n=200)
            if entries:
                with ami_lock:
                    outgoing = [m for m in inbox if m["dir"] == "out"]
                    inbox.clear()
                    inbox.extend(entries + outgoing)
                log.info(f"SMS log osvežen: {len(entries)} dolaznih poruka")
        except Exception as e:
            log.warning(f"SMS watcher greška: {e}")
        time.sleep(30)


# ══════════════════════════════════════════════════════════════════════════════
#  AMI klijent
# ══════════════════════════════════════════════════════════════════════════════

class AMIClient:
    """Sinhroni TCP klijent za Asterisk Manager Interface."""

    def __init__(self, host, port, user, secret, timeout=8):
        self.host = host
        self.port = port
        self.user = user
        self.secret = secret
        self.timeout = timeout

    def _connect(self):
        s = socket.create_connection((self.host, self.port), timeout=self.timeout)
        s.settimeout(self.timeout)
        return s

    def _read_banner(self, s):
        """Čita AMI banner koji završava sa samo \\r\\n."""
        buf = b""
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
            if buf.endswith(b"\r\n"):
                break
        return buf.decode("utf-8", errors="replace")

    def _read_block(self, s):
        """Čita jedan AMI blok koji završava sa \\r\\n\\r\\n."""
        buf = b""
        while True:
            chunk = s.recv(4096)
            if not chunk:
                break
            buf += chunk
            if b"\r\n\r\n" in buf:
                break
        return buf.decode("utf-8", errors="replace")

    def _parse(self, block):
        result = {}
        for line in block.strip().split("\r\n"):
            if ": " in line:
                k, _, v = line.partition(": ")
                result[k.strip()] = v.strip()
        return result

    def _login(self, s):
        # Banner završava sa \r\n (ne \r\n\r\n) — čitaj posebno
        self._read_banner(s)
        cmd = (
            f"Action: Login\r\n"
            f"Username: {self.user}\r\n"
            f"Secret: {self.secret}\r\n\r\n"
        )
        s.sendall(cmd.encode())
        resp = self._parse(self._read_block(s))
        if resp.get("Response") != "Success":
            raise ConnectionError(f"AMI login failed: {resp.get('Message', 'unknown')}")

    def _logoff(self, s):
        try:
            s.sendall(b"Action: Logoff\r\n\r\n")
        except Exception:
            pass
        finally:
            s.close()

    def ping(self):
        """Vraća True ako je AMI dostupan."""
        try:
            s = self._connect()
            self._login(s)
            s.sendall(b"Action: Ping\r\n\r\n")
            resp = self._parse(self._read_block(s))
            self._logoff(s)
            return resp.get("Response") == "Success" or resp.get("Ping") == "Pong"
        except Exception as e:
            log.warning(f"AMI ping greška: {e}")
            return False

    def send_sms(self, number, message):
        """
        Šalje SMS putem chan_dongle koristeći AMI Command action.
        Ekvivalent: asterisk -rx "dongle sms PortMobilni +381XXXXXXXX Tekst"
        """
        # Konverzija broja: 06x -> +3816x
        if number.startswith("0"):
            number = "+381" + number[1:]

        s = self._connect()
        try:
            self._login(s)
            cmd = f"dongle sms {GSM_MODEM} {number} {message}"
            action = (
                f"Action: Command\r\n"
                f"Command: {cmd}\r\n\r\n"
            )
            s.sendall(action.encode())
            resp = self._parse(self._read_block(s))
            self._logoff(s)
            # Command action uvek vraca Response: Follows ili Success
            if resp.get("Response") in ("Follows", "Success"):
                return True, "OK"
            else:
                return False, resp.get("Message", resp.get("Output", "AMI greška"))
        except Exception as e:
            try:
                s.close()
            except Exception:
                pass
            return False, str(e)


ami = AMIClient(AMI_HOST, AMI_PORT, AMI_USER, AMI_SECRET)


# ══════════════════════════════════════════════════════════════════════════════
#  AMI Event listener (za prijem dolaznih SMS-ova)
# ══════════════════════════════════════════════════════════════════════════════

def ami_event_listener():
    """
    Drži stalnu konekciju na AMI i osluškuje Message evente.
    Pokreće se u pozadinskom threadu.
    """
    global ami_connected
    while True:
        try:
            log.info(f"Konekcija na AMI {AMI_HOST}:{AMI_PORT}...")
            s = socket.create_connection((AMI_HOST, AMI_PORT), timeout=10)
            s.settimeout(30)

            # Banner
            s.recv(4096)

            # Login
            cmd = (
                f"Action: Login\r\n"
                f"Username: {AMI_USER}\r\n"
                f"Secret: {AMI_SECRET}\r\n"
                f"Events: on\r\n\r\n"
            )
            s.sendall(cmd.encode())

            buf = ""
            logged_in = False

            while True:
                try:
                    data = s.recv(4096)
                except socket.timeout:
                    continue
                if not data:
                    break
                buf += data.decode("utf-8", errors="replace")

                while "\r\n\r\n" in buf:
                    block, buf = buf.split("\r\n\r\n", 1)
                    event = {}
                    for line in block.strip().split("\r\n"):
                        if ": " in line:
                            k, _, v = line.partition(": ")
                            event[k.strip()] = v.strip()

                    if not logged_in:
                        if event.get("Response") == "Success":
                            logged_in = True
                            with ami_lock:
                                ami_connected = True
                            log.info("AMI event listener: prijavljen")
                        elif event.get("Response") == "Error":
                            raise ConnectionError("AMI login odbijen")
                    else:
                        # Provjeri da li je SMS event
                        ev_type = event.get("Event", "")
                        if ev_type in ("MessageReceived", "Message"):
                            from_num = event.get("From", event.get("CallerID", "Nepoznat"))
                            body     = event.get("Body", event.get("Message", ""))
                            if body:
                                entry = {
                                    "dir":  "in",
                                    "from": from_num,
                                    "to":   GSM_MODEM,
                                    "body": body,
                                    "ts":   datetime.now().strftime("%d.%m.%Y %H:%M:%S")
                                }
                                with ami_lock:
                                    inbox.insert(0, entry)
                                    if len(inbox) > 200:
                                        inbox.pop()
                                log.info(f"Primljen SMS od {from_num}: {body[:40]}...")

        except Exception as e:
            log.error(f"AMI event listener greška: {e}")
            with ami_lock:
                ami_connected = False

        log.info("AMI event listener: reconect za 10s...")
        time.sleep(10)


# ══════════════════════════════════════════════════════════════════════════════
#  HTTP handler
# ══════════════════════════════════════════════════════════════════════════════

HTML_PAGE = r"""<!DOCTYPE html>
<html lang="sr">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Asterisk SMS</title>
<link rel="icon" type="image/png" href="data:image/png;base64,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">
<style>
*{box-sizing:border-box;margin:0;padding:0}
body{font-family:'Segoe UI',system-ui,sans-serif;background:#0f1117;color:#e2e4ed;min-height:100vh;display:flex;flex-direction:column}
header{background:#151821;border-bottom:1px solid #252840;padding:14px 24px;display:flex;align-items:center;gap:12px}
.logo{width:32px;height:32px;display:flex;align-items:center;justify-content:center;flex-shrink:0}
header h1{font-size:15px;font-weight:600;letter-spacing:.5px}
.status{margin-left:auto;display:flex;align-items:center;gap:7px;font-size:12px;color:#8b93a7}
.dot{width:8px;height:8px;border-radius:50%;background:#8b93a7;transition:background .3s}
.dot.ok{background:#22c55e}
.dot.err{background:#ef4444}
main{flex:1;display:grid;grid-template-columns:360px 1fr;max-height:calc(100vh - 61px);overflow:hidden}
.sidebar{background:#151821;border-right:1px solid #252840;display:flex;flex-direction:column;overflow-y:auto}
.s-head{padding:16px 20px 12px;border-bottom:1px solid #252840;font-size:11px;font-weight:600;letter-spacing:1.5px;color:#8b93a7;text-transform:uppercase}
.s-body{padding:18px 20px;display:flex;flex-direction:column;gap:14px;flex:1}
label{display:block;font-size:11px;color:#8b93a7;margin-bottom:5px;letter-spacing:.5px;text-transform:uppercase}
input,textarea{width:100%;background:#1e2235;border:1px solid #2d3354;border-radius:8px;color:#e2e4ed;font-family:inherit;font-size:13px;padding:9px 12px;outline:none;transition:border-color .15s}
input:focus,textarea:focus{border-color:#3b5bdb}
textarea{resize:none;height:100px;line-height:1.5}
.char-wrap{margin-top:5px}
.char-bar-bg{height:3px;background:#252840;border-radius:2px;overflow:hidden}
.char-bar-fill{height:100%;width:0%;background:#3b5bdb;border-radius:2px;transition:width .08s,background .08s}
.char-row{display:flex;justify-content:flex-end;margin-top:4px;font-size:11px;color:#8b93a7}
.char-row span{font-variant-numeric:tabular-nums}
.char-row span.warn{color:#f59e0b}
.char-row span.over{color:#ef4444}
.send-btn{padding:10px 16px;background:#3b5bdb;color:#fff;border:none;border-radius:8px;font-family:inherit;font-size:13px;font-weight:500;cursor:pointer;display:flex;align-items:center;justify-content:center;gap:8px;transition:background .15s}
.send-btn:hover{background:#2f4ac0}
.send-btn:disabled{opacity:.5;cursor:not-allowed}
.toast{padding:9px 13px;border-radius:8px;font-size:12px;display:none;line-height:1.4}
.toast.ok{background:#052e16;color:#86efac;border:1px solid #166534}
.toast.err{background:#2d0a0a;color:#fca5a5;border:1px solid #991b1b}
.s-foot{padding:14px 20px;border-top:1px solid #252840;margin-top:auto}
.settings-toggle{width:100%;background:transparent;border:none;color:#8b93a7;font-family:inherit;font-size:11px;letter-spacing:1px;text-transform:uppercase;cursor:pointer;display:flex;align-items:center;gap:6px;padding:0}
.settings-toggle:hover{color:#e2e4ed}
.settings-panel{display:none;margin-top:12px;display:flex;flex-direction:column;gap:10px}
.settings-panel.open{display:flex}
.settings-panel.closed{display:none}
.settings-grid{display:grid;grid-template-columns:1fr 1fr;gap:8px}
.save-btn{padding:8px;background:transparent;border:1px solid #3b5bdb;border-radius:7px;color:#93c5fd;font-family:inherit;font-size:11px;letter-spacing:.5px;cursor:pointer;transition:background .15s}
.save-btn:hover{background:#1e3a8a}
.modem-tag{display:inline-flex;align-items:center;gap:6px;background:#1e2235;border:1px solid #2d3354;border-radius:6px;padding:6px 10px;font-size:11px;color:#8b93a7}
.modem-tag strong{color:#e2e4ed}
.inbox-panel{display:flex;flex-direction:column;overflow:hidden}
.i-head{padding:14px 20px;border-bottom:1px solid #252840;display:flex;align-items:center;gap:8px;font-size:11px;font-weight:600;letter-spacing:1.5px;color:#8b93a7;text-transform:uppercase;flex-shrink:0}
.badge{background:#1e3a8a;color:#93c5fd;font-size:10px;padding:2px 8px;border-radius:10px;font-weight:500}
.refresh-btn{margin-left:auto;padding:5px 12px;background:transparent;border:1px solid #252840;border-radius:6px;color:#8b93a7;font-family:inherit;font-size:11px;cursor:pointer;transition:border-color .15s,color .15s}
.refresh-btn:hover{border-color:#3b5bdb;color:#93c5fd}
.msgs{flex:1;overflow-y:auto;padding:14px 18px;display:flex;flex-direction:column;gap:10px}
.empty{flex:1;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:8px;color:#4b5270;padding:40px}
.empty svg{width:40px;height:40px;opacity:.4}
.empty p{font-size:13px}
.msg{background:#151821;border:1px solid #252840;border-radius:10px;padding:11px 14px;border-left:3px solid #252840}
.msg.out{border-left-color:#3b5bdb}
.msg.in{border-left-color:#22c55e}
.msg-top{display:flex;align-items:center;gap:8px;margin-bottom:5px}
.msg-num{font-size:13px;font-weight:500;flex:1;color:#e2e4ed}
.msg-lbl{font-size:10px;padding:2px 8px;border-radius:6px;letter-spacing:.5px;font-weight:500}
.msg-lbl.out{background:#1e3a8a;color:#93c5fd}
.msg-lbl.in{background:#052e16;color:#86efac}
.msg-txt{font-size:13px;color:#c4c9d9;line-height:1.5;word-break:break-word}
.msg-ts{font-size:11px;color:#4b5270;margin-top:5px}
.msg:hover{border-color:#3b5bdb;background:#1a1e30}
.reply-hint{font-size:13px;color:#3b5bdb;opacity:0;transition:opacity .15s;margin-left:4px}
.msg:hover .reply-hint{opacity:1}
::-webkit-scrollbar{width:4px}
::-webkit-scrollbar-track{background:transparent}
::-webkit-scrollbar-thumb{background:#252840;border-radius:2px}
</style>
</head>
<body>
<header>
  <div class="logo"><img src="data:image/png;base64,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" style="width:22px;height:22px;object-fit:contain"></div>
  <h1>Asterisk SMS &mdash; Servis Port</h1>
  <div class="status">
    <div class="dot" id="dot"></div>
    <span id="statusTxt">proverava se...</span>
  </div>
</header>
<main>
  <div class="sidebar">
    <div class="s-head">Pošalji SMS</div>
    <div class="s-body">
      <div>
        <label>Broj primaoca</label>
        <input type="tel" id="number" placeholder="npr. 0601234567" autocomplete="off">
      </div>
      <div>
        <label>Poruka</label>
        <textarea id="msg" maxlength="160" placeholder="Ukucaj poruku..."></textarea>
        <div class="char-wrap">
          <div class="char-bar-bg"><div class="char-bar-fill" id="barFill"></div></div>
          <div class="char-row"><span id="charTxt">0 / 160</span></div>
        </div>
      </div>
      <button class="send-btn" id="sendBtn" onclick="doSend()">
        <svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg>
        Pošalji
      </button>
      <div class="toast" id="toast"></div>
    </div>
    <div class="s-foot">
      <div class="modem-tag" style="margin-bottom:12px">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><rect x="5" y="2" width="14" height="20" rx="2"/><line x1="12" y1="18" x2="12" y2="18"/></svg>
        GSM modem: <strong>__MODEM__</strong>
      </div>
      <button class="settings-toggle" onclick="toggleSettings()">
        <svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 0 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 0 1-4 0v-.09A1.65 1.65 0 0 0 9 19.4a1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 0 1-2.83-2.83l.06-.06A1.65 1.65 0 0 0 4.68 15a1.65 1.65 0 0 0-1.51-1H3a2 2 0 0 1 0-4h.09A1.65 1.65 0 0 0 4.6 9a1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 0 1 2.83-2.83l.06.06A1.65 1.65 0 0 0 9 4.68a1.65 1.65 0 0 0 1-1.51V3a2 2 0 0 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 0 1 2.83 2.83l-.06.06A1.65 1.65 0 0 0 19.4 9a1.65 1.65 0 0 0 1.51 1H21a2 2 0 0 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>
        AMI podešavanja
      </button>
      <div class="settings-panel closed" id="settingsPanel">
        <div class="settings-grid">
          <div>
            <label>AMI Host</label>
            <input type="text" id="cfgHost" value="__AMI_HOST__">
          </div>
          <div>
            <label>AMI Port</label>
            <input type="text" id="cfgPort" value="__AMI_PORT__">
          </div>
        </div>
        <div>
          <label>Korisnik</label>
          <input type="text" id="cfgUser" value="__AMI_USER__">
        </div>
        <div>
          <label>Lozinka</label>
          <input type="password" id="cfgSecret" value="__AMI_SECRET__">
        </div>
        <div>
          <label>GSM Modem</label>
          <input type="text" id="cfgModem" value="__MODEM__">
        </div>
        <div>
          <label>Putanja do sms.txt</label>
          <input type="text" id="cfgSmsLog" value="__SMS_LOG__">
        </div>
        <button class="save-btn" onclick="saveSettings()">Sačuvaj i restartuj servis</button>
        <div class="toast" id="toastCfg"></div>
      </div>
    </div>
  </div>
  <div class="inbox-panel">
    <div class="i-head">
      Inbox
      <span class="badge" id="badge">0</span>
      <button class="refresh-btn" onclick="loadInbox()">&#8635; Osveži</button>
    </div>
    <div class="msgs" id="msgs">
      <div class="empty" id="emptyEl">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/></svg>
        <p>Nema poruka</p>
      </div>
    </div>
  </div>
</main>
<script>
var msgs=[];
document.getElementById('msg').addEventListener('input',function(){
  var n=this.value.length;
  var pct=Math.round(n/160*100);
  var f=document.getElementById('barFill');
  var t=document.getElementById('charTxt');
  f.style.width=pct+'%';
  f.style.background=n>=160?'#ef4444':n>=130?'#f59e0b':'#3b5bdb';
  t.textContent=n+' / 160';
  t.className=n>=160?'over':n>=130?'warn':'';
});
async function doSend(){
  var num=document.getElementById('number').value.trim();
  var m=document.getElementById('msg').value.trim();
  if(!num||!m){showToast('Unesite broj i poruku.','err');return;}
  var btn=document.getElementById('sendBtn');
  btn.disabled=true;btn.textContent='Šalje se...';
  try{
    var r=await fetch('/api/sms/send',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({number:num,message:m})});
    var d=await r.json();
    if(d.ok){
      showToast('Poruka poslata na '+num,'ok');
      msgs.unshift({dir:'out',from:'__MODEM__',to:num,body:m,ts:new Date().toLocaleString('sr')});
      document.getElementById('msg').value='';
      document.getElementById('barFill').style.width='0%';
      document.getElementById('charTxt').textContent='0 / 160';
      render();
    }else{showToast(d.error||'Greška pri slanju','err');}
  }catch(e){showToast('Greška konekcije sa serverom','err');}
  btn.disabled=false;
  btn.innerHTML='<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><line x1="22" y1="2" x2="11" y2="13"/><polygon points="22 2 15 22 11 13 2 9 22 2"/></svg> Pošalji';
}
async function ping(){
  try{
    var r=await fetch('/api/ami/ping');var d=await r.json();
    document.getElementById('dot').className='dot '+(d.ok?'ok':'err');
    document.getElementById('statusTxt').textContent=d.ok?'AMI konekcija OK':'AMI nedostupan';
  }catch(e){document.getElementById('dot').className='dot err';document.getElementById('statusTxt').textContent='Server nedostupan';}
}
async function loadInbox(){
  try{
    var r=await fetch('/api/sms/inbox');var d=await r.json();
    if(d.messages){
      var out=msgs.filter(x=>x.dir==='out');
      msgs=[...d.messages,...out];
      render();
    }
  }catch(e){}
}
function render(){
  var el=document.getElementById('msgs');
  document.getElementById('badge').textContent=msgs.length;
  if(!msgs.length){el.innerHTML='<div class="empty" id="emptyEl"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M4 4h16c1.1 0 2 .9 2 2v12c0 1.1-.9 2-2 2H4c-1.1 0-2-.9-2-2V6c0-1.1.9-2 2-2z"/><polyline points="22,6 12,13 2,6"/></svg><p>Nema poruka</p></div>';return;}
  el.innerHTML=msgs.map(function(m){
    var who=m.dir==='in'?esc(m.from):'&rarr; '+esc(m.to);
    var lbl=m.dir==='in'?'DOLAZNA':'ODLAZNA';
    var replyNum=m.dir==='in'?m.from:m.to;
    return '<div class="msg '+m.dir+'" data-reply="'+esc(replyNum)+'" title="Klikni za odgovor" style="cursor:pointer"><div class="msg-top"><span class="msg-num">'+who+'</span><span class="msg-lbl '+m.dir+'">'+lbl+'</span><span class="reply-hint">&#8617;</span></div><div class="msg-txt">'+esc(m.body)+'</div><div class="msg-ts">'+esc(m.ts||'')+'</div></div>';
  }).join('');
}
function showToast(txt,type){
  var t=document.getElementById('toast');t.textContent=txt;t.className='toast '+type;t.style.display='block';
  clearTimeout(t._t);t._t=setTimeout(function(){t.style.display='none';},4500);
}
function esc(s){return String(s||'').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}
function toggleSettings(){
  var p=document.getElementById('settingsPanel');
  p.classList.toggle('open');p.classList.toggle('closed');
}
async function saveSettings(){
  var payload={
    ami_host:document.getElementById('cfgHost').value.trim(),
    ami_port:parseInt(document.getElementById('cfgPort').value.trim()),
    ami_user:document.getElementById('cfgUser').value.trim(),
    ami_secret:document.getElementById('cfgSecret').value.trim(),
    gsm_modem:document.getElementById('cfgModem').value.trim(),
    sms_log:document.getElementById('cfgSmsLog').value.trim()
  };
  try{
    var r=await fetch('/api/config/save',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
    var d=await r.json();
    var t=document.getElementById('toastCfg');
    if(d.ok){
      t.textContent='Sačuvano. Servis se restartuje...';t.className='toast ok';t.style.display='block';
      setTimeout(function(){location.reload();},3000);
    } else {
      t.textContent=d.error||'Greška';t.className='toast err';t.style.display='block';
    }
  } catch(e){
    var t=document.getElementById('toastCfg');
    t.textContent='Greška konekcije';t.className='toast err';t.style.display='block';
  }
}
function replyTo(num){
  document.getElementById('number').value=num;
  document.getElementById('msg').focus();
}
document.addEventListener('click',function(e){
  var card=e.target.closest('[data-reply]');
  if(card) replyTo(card.getAttribute('data-reply'));
});
ping();loadInbox();
setInterval(ping,30000);setInterval(loadInbox,12000);
</script>
</body>
</html>
""".replace("__MODEM__", GSM_MODEM
).replace("__AMI_HOST__", AMI_HOST
).replace("__AMI_PORT__", str(AMI_PORT)
).replace("__AMI_USER__", AMI_USER
).replace("__AMI_SECRET__", AMI_SECRET
).replace("__SMS_LOG__", SMS_LOG)


def is_local(ip):
    return (
        ip == "127.0.0.1"
        or ip.startswith("192.168.")
        or ip.startswith("10.")
        or any(ip.startswith(f"172.{i}.") for i in range(16, 32))
    )


class Handler(BaseHTTPRequestHandler):

    def log_message(self, fmt, *args):
        log.info(f"HTTP {self.address_string()} {fmt % args}")

    def _check_local(self):
        client_ip = self.client_address[0]
        if not is_local(client_ip):
            log.warning(f"Odbijen pristup sa {client_ip}")
            self.send_error(403, "Forbidden: samo lokalna mreza")
            return False
        return True

    def _json(self, data, status=200):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _html(self, content):
        body = content.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self._check_local():
            return
        path = urlparse(self.path).path

        if path in ("/", "/index.html"):
            self._html(HTML_PAGE)

        elif path == "/api/ami/ping":
            with ami_lock:
                ok = ami_connected
            self._json({"ok": ok})

        elif path == "/api/sms/inbox":
            with ami_lock:
                data = list(inbox)
            self._json({"messages": data})

        elif path == "/api/status":
            with ami_lock:
                conn = ami_connected
            self._json({"ok": True, "ami_connected": conn, "inbox_count": len(inbox)})

        elif path == "/api/config/get":
            self._json({
                "ok": True,
                "ami_host":   AMI_HOST,
                "ami_port":   AMI_PORT,
                "ami_user":   AMI_USER,
                "gsm_modem":  GSM_MODEM,
                "sms_log":    SMS_LOG,
            })

        else:
            self.send_error(404)

    def do_POST(self):
        if not self._check_local():
            return
        path = urlparse(self.path).path

        if path == "/api/sms/send":
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw)
            except Exception:
                self._json({"ok": False, "error": "Neispravan JSON"}, 400)
                return

            number  = str(payload.get("number", "")).strip()
            message = str(payload.get("message", "")).strip()

            if not number or not message:
                self._json({"ok": False, "error": "Nedostaju polja: number, message"}, 400)
                return
            if len(message) > 160:
                self._json({"ok": False, "error": "Poruka ne sme biti duža od 160 znakova"}, 400)
                return

            ok, err = ami.send_sms(number, message)
            if ok:
                entry = {
                    "dir":  "out",
                    "from": GSM_MODEM,
                    "to":   number,
                    "body": message,
                    "ts":   datetime.now().strftime("%d.%m.%Y %H:%M:%S")
                }
                with ami_lock:
                    inbox.insert(0, entry)
                log.info(f"SMS poslat na {number}: {message[:40]}...")
                self._json({"ok": True})
            else:
                log.error(f"SMS greška za {number}: {err}")
                self._json({"ok": False, "error": err}, 500)
        elif path == "/api/config/save":
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length)
            try:
                data = json.loads(raw)
            except Exception:
                self._json({"ok": False, "error": "Neispravan JSON"}, 400)
                return
            try:
                save_config(data)
                self._json({"ok": True})
                def restart():
                    time.sleep(3)
                    os.system("systemctl restart sms-ami")
                threading.Thread(target=restart, daemon=True).start()
            except Exception as e:
                self._json({"ok": False, "error": str(e)}, 500)
            return

        else:
            self.send_error(404)

    def do_OPTIONS(self):
        self.send_response(204)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()


# ══════════════════════════════════════════════════════════════════════════════
#  Instalacija systemd servisa
# ══════════════════════════════════════════════════════════════════════════════

SYSTEMD_UNIT = f"""[Unit]
Description=Asterisk AMI SMS Server
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory={os.path.dirname(os.path.abspath(__file__))}
ExecStart=/usr/bin/python3 {os.path.abspath(__file__)}
Restart=on-failure
RestartSec=5
TimeoutStopSec=5
KillMode=mixed
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
"""

def install_service():
    unit_path = "/etc/systemd/system/sms-ami.service"
    print(f"Zapisujem servis u {unit_path}...")
    with open(unit_path, "w") as f:
        f.write(SYSTEMD_UNIT)
    os.system("systemctl daemon-reload")
    os.system("systemctl enable sms-ami.service")
    os.system("systemctl start sms-ami.service")
    print("Servis instaliran i pokrenut.")
    print("Proveri status: systemctl status sms-ami")
    print(f"Logovi: journalctl -u sms-ami -f")


# ══════════════════════════════════════════════════════════════════════════════
#  Main
# ══════════════════════════════════════════════════════════════════════════════

def main():
    if "--install" in sys.argv:
        install_service()
        return

    # Pokreni AMI event listener u pozadinskom threadu
    t = threading.Thread(target=ami_event_listener, daemon=True, name="ami-events")
    t.start()

    # Pokreni SSH SMS log watcher u pozadinskom threadu
    w = threading.Thread(target=sms_log_watcher, daemon=True, name="sms-watcher")
    w.start()

    class ThreadedHTTPServer(ThreadingMixIn, HTTPServer):
        allow_reuse_address = True
        daemon_threads = True
    server = ThreadedHTTPServer(("0.0.0.0", HTTP_PORT), Handler)

    def shutdown(sig, frame):
        log.info("Gašenje servera...")
        server.shutdown()
        sys.exit(0)

    signal.signal(signal.SIGINT,  shutdown)
    signal.signal(signal.SIGTERM, shutdown)

    log.info(f"SMS server pokrenut na http://0.0.0.0:{HTTP_PORT}")
    log.info(f"AMI: {AMI_HOST}:{AMI_PORT} | Modem: {GSM_MODEM}")
    log.info("Instaliraj kao servis: sudo python3 server.py --install")
    server.serve_forever()


if __name__ == "__main__":
    main()

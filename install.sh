#!/bin/bash
# ══════════════════════════════════════════════════════════════════════════════
#  Asterisk SMS Panel — instalaciona skripta
#  Upotreba: sudo bash install.sh
# ══════════════════════════════════════════════════════════════════════════════

set -e

INSTALL_DIR="/opt/sms-ami"
SERVICE_NAME="sms-ami"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m'

info()    { echo -e "${GREEN}[INFO]${NC} $1"; }
warn()    { echo -e "${YELLOW}[WARN]${NC} $1"; }
error()   { echo -e "${RED}[ERROR]${NC} $1"; exit 1; }

# ── Provera root privilegija ──────────────────────────────────────────────────
if [ "$EUID" -ne 0 ]; then
    error "Pokretati sa sudo: sudo bash install.sh"
fi

info "Asterisk SMS Panel — instalacija"
echo "────────────────────────────────────────"

# ── Provera OS-a ──────────────────────────────────────────────────────────────
if [ -f /etc/os-release ]; then
    . /etc/os-release
    info "OS: $PRETTY_NAME"
else
    warn "Nije moguće utvrditi OS. Nastavljam..."
fi

# ── Instalacija Python3 ───────────────────────────────────────────────────────
info "Proveravam Python3..."

if command -v python3 &>/dev/null; then
    PYTHON_VER=$(python3 --version 2>&1)
    info "Python3 već instaliran: $PYTHON_VER"
else
    warn "Python3 nije pronađen. Instaliram..."
    if command -v apt-get &>/dev/null; then
        apt-get update -qq
        apt-get install -y python3
    elif command -v yum &>/dev/null; then
        yum install -y python3
    elif command -v dnf &>/dev/null; then
        dnf install -y python3
    else
        error "Nije moguće instalirati Python3 — nepoznat package manager."
    fi
    info "Python3 instaliran: $(python3 --version)"
fi

# Proveri minimalnu verziju (3.6+)
PY_MINOR=$(python3 -c "import sys; print(sys.version_info.minor)")
PY_MAJOR=$(python3 -c "import sys; print(sys.version_info.major)")
if [ "$PY_MAJOR" -lt 3 ] || { [ "$PY_MAJOR" -eq 3 ] && [ "$PY_MINOR" -lt 6 ]; }; then
    error "Potreban Python 3.6 ili noviji. Pronađen: $(python3 --version)"
fi

# ── Kreiranje install direktorijuma ───────────────────────────────────────────
info "Kreiranje direktorijuma: $INSTALL_DIR"
mkdir -p "$INSTALL_DIR"

# ── Kopiranje server.py ───────────────────────────────────────────────────────
if [ ! -f "$SCRIPT_DIR/server.py" ]; then
    error "server.py nije pronađen u: $SCRIPT_DIR"
fi

info "Kopiranje server.py u $INSTALL_DIR..."
cp "$SCRIPT_DIR/server.py" "$INSTALL_DIR/server.py"
chmod 755 "$INSTALL_DIR/server.py"

# ── Kopiranje config.ini.example ako postoji ──────────────────────────────────
if [ -f "$SCRIPT_DIR/config.ini.example" ] && [ ! -f "$INSTALL_DIR/config.ini" ]; then
    info "Kopiranje config.ini.example..."
    cp "$SCRIPT_DIR/config.ini.example" "$INSTALL_DIR/config.ini.example"
fi

# ── Kreiranje config.ini (ako ne postoji) ─────────────────────────────────────
if [ ! -f "$INSTALL_DIR/config.ini" ]; then
    info "Pokretanje server.py za kreiranje config.ini..."
    set +e
    python3 "$INSTALL_DIR/server.py" 2>&1
    set -e

    if [ ! -f "$INSTALL_DIR/config.ini" ]; then
        warn "config.ini nije kreiran automatski. Kopiram iz example..."
        if [ -f "$INSTALL_DIR/config.ini.example" ]; then
            cp "$INSTALL_DIR/config.ini.example" "$INSTALL_DIR/config.ini"
        else
            error "Nije moguće kreirati config.ini. Kopiraj config.ini.example ručno."
        fi
    fi

    echo ""
    warn "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    warn "  Podesi kredencijale u: $INSTALL_DIR/config.ini"
    warn "  Pa ponovo pokreni instalaciju: sudo bash install.sh"
    warn "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    echo ""
    exit 0
fi

info "config.ini pronađen: $INSTALL_DIR/config.ini"

# ── Validacija config.ini ─────────────────────────────────────────────────────
CFG_SECRET=$(python3 -c "
import configparser, sys
c = configparser.ConfigParser()
c.read('$INSTALL_DIR/config.ini')
print(c.get('ami', 'secret', fallback=''))
")

if [ "$CFG_SECRET" = "your_ami_secret" ]; then
    warn "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
    warn "  UPOZORENJE: config.ini ima default vrednosti!"
    warn "  Podesi kredencijale pre korišćenja."
    warn "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━"
fi

# ── Kreiranje systemd service fajla ───────────────────────────────────────────
info "Kreiranje systemd servisa: $SERVICE_NAME"

PYTHON_BIN=$(command -v python3)

cat > "/etc/systemd/system/${SERVICE_NAME}.service" << UNIT
[Unit]
Description=Asterisk AMI SMS Server
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=${INSTALL_DIR}
ExecStart=${PYTHON_BIN} ${INSTALL_DIR}/server.py
Restart=on-failure
RestartSec=5
TimeoutStopSec=5
KillMode=mixed
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
UNIT

# ── Aktivacija servisa ────────────────────────────────────────────────────────
info "Učitavanje systemd konfiguracije..."
systemctl daemon-reload

info "Aktiviranje servisa (auto-start pri boot-u)..."
systemctl enable "$SERVICE_NAME"

# Zaustavi stari servis ako radi
if systemctl is-active --quiet "$SERVICE_NAME"; then
    info "Zaustavljam stari servis..."
    systemctl stop "$SERVICE_NAME"
    sleep 2
fi

# Oslobodi port ako je zauzet
HTTP_PORT=$(python3 -c "
import configparser
c = configparser.ConfigParser()
c.read('$INSTALL_DIR/config.ini')
print(c.get('http', 'port', fallback='7000'))
")

if lsof -ti ":$HTTP_PORT" &>/dev/null; then
    warn "Port $HTTP_PORT je zauzet. Oslobađam..."
    kill -9 $(lsof -ti ":$HTTP_PORT") 2>/dev/null || true
    sleep 1
fi

info "Pokretanje servisa..."
systemctl start "$SERVICE_NAME"
sleep 2

# ── Status ────────────────────────────────────────────────────────────────────
if systemctl is-active --quiet "$SERVICE_NAME"; then
    echo ""
    echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo -e "${GREEN}  Instalacija uspešna!${NC}"
    echo -e "${GREEN}  Panel: http://$(hostname -I | awk '{print $1}'):${HTTP_PORT}${NC}"
    echo -e "${GREEN}━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━${NC}"
    echo ""
    echo "  Upravljanje servisom:"
    echo "    sudo systemctl status $SERVICE_NAME"
    echo "    sudo systemctl restart $SERVICE_NAME"
    echo "    journalctl -u $SERVICE_NAME -f"
    echo ""
else
    echo ""
    error "Servis nije pokrenut. Proveri logove: journalctl -u $SERVICE_NAME -n 20"
fi

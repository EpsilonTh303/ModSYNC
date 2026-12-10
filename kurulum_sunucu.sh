#!/usr/bin/env bash
set -euo pipefail

REPO_URL="https://github.com/EpsilonTh303/ModSYNC.git"
INSTALL_DIR="${MODSYNC_DIR:-$HOME/ModSYNC}"

echo "============================================================"
echo "    MINECRAFT MODSYNC - LINUX SUNUCU TEK KOMUT KURULUMU"
echo "============================================================"

if ! command -v python3 >/dev/null 2>&1; then
  echo "[!] python3 bulunamadi. Lutfen python3 kurun (orn: sudo apt install -y python3)."
  exit 1
fi

if [ -d "$INSTALL_DIR/.git" ]; then
  echo "[1/4] Mevcut kurulum guncelleniyor: $INSTALL_DIR"
  git -C "$INSTALL_DIR" pull --ff-only
else
  echo "[1/4] ModSYNC indiriliyor: $INSTALL_DIR"
  if command -v git >/dev/null 2>&1; then
    git clone "$REPO_URL" "$INSTALL_DIR"
  else
    echo "[!] git bulunamadi. Lutfen git kurun (orn: sudo apt install -y git)."
    exit 1
  fi
fi

echo ""
echo "[2/4] Sunucu ayarlari (Enter = varsayilan):"
read -rp "Sunucu adi [Bizim Minecraft Sunucusu]: " S_NAME </dev/tty || true
S_NAME="${S_NAME:-Bizim Minecraft Sunucusu}"

read -rp "Minecraft surumu [1.20.1]: " S_MC </dev/tty || true
S_MC="${S_MC:-1.20.1}"

read -rp "Mod dagitim portu [8085]: " S_PORT </dev/tty || true
S_PORT="${S_PORT:-8085}"

read -rp "Minecraft sunucu mods klasoru yolu [$INSTALL_DIR/server/mods]: " S_MODS </dev/tty || true
S_MODS="${S_MODS:-$INSTALL_DIR/server/mods}"

read -rp "API Anahtari / Sifre (Bos = sifresiz): " S_KEY </dev/tty || true

python3 - "$INSTALL_DIR/server/server_config.json" "$S_NAME" "$S_MC" "$S_PORT" "$S_MODS" "$S_KEY" <<'PY'
import json, sys, pathlib
cfg_path, name, mc, port, mods_dir, api_key = sys.argv[1:]
cfg = {
    "host": "0.0.0.0",
    "port": int(port),
    "server_name": name,
    "mc_version": mc,
    "loader": "Forge / Fabric",
    "mods_dir": mods_dir,
    "client_only_dir": "./client_mods",
    "api_key": api_key,
    "exclude_patterns": [
        "*-server.jar",
        "spark-*-bukkit.jar",
        "Chunky-*.jar",
    ],
}
pathlib.Path(cfg_path).write_text(json.dumps(cfg, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY

echo "[3/4] Guvenlik duvari (UFW) kontrol ediliyor..."
if command -v ufw >/dev/null 2>&1 && sudo -n true 2>/dev/null; then
  sudo ufw allow "${S_PORT}/tcp" >/dev/null 2>&1 || true
  echo "      UFW uzerinde ${S_PORT}/tcp acildi."
else
  echo "      Not: Sunucuda firewall varsa ${S_PORT}/tcp portuna izin vermeyi unutmayin."
fi

echo "[4/4] Baslatma secenegi:"
read -rp "7/24 arka planda calismasi icin systemd servisi kurulsun mu? (e/H): " INSTALL_SVC </dev/tty || true
if [[ "${INSTALL_SVC,,}" == "e" || "${INSTALL_SVC,,}" == "y" ]]; then
  SERVICE_FILE="/etc/systemd/system/modsync.service"
  RUN_USER="$(whoami)"
  sudo tee "$SERVICE_FILE" >/dev/null <<EOF
[Unit]
Description=Minecraft ModSync Dagitim Sunucusu
After=network.target

[Service]
Type=simple
User=${RUN_USER}
WorkingDirectory=${INSTALL_DIR}/server
ExecStart=/usr/bin/python3 ${INSTALL_DIR}/server/mod_server.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
  sudo systemctl daemon-reload
  sudo systemctl enable --now modsync.service
  echo ""
  echo "Tamamlandi! ModSync servisi arka planda calisiyor."
  echo "Durum kontrol: sudo systemctl status modsync"
else
  echo ""
  echo "Kurulum tamamlandi! Baslatmak icin:"
  echo "  cd \"$INSTALL_DIR/server\" && python3 mod_server.py"
fi

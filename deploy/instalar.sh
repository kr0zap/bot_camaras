#!/usr/bin/env bash
# Instala el bot de camaras como servicio 24/7 en una VM Ubuntu (Oracle Cloud Free).
# Uso (en la VM):  curl -fsSL https://raw.githubusercontent.com/kr0zap/bot_camaras/main/deploy/instalar.sh | bash
set -euo pipefail

DIR="$HOME/bot_camaras"
echo "==> Instalando dependencias del sistema"
sudo apt-get update -y
sudo apt-get install -y git python3 python3-venv

echo "==> Descargando / actualizando el codigo"
if [ -d "$DIR/.git" ]; then
  # conserva las alertas de esta maquina al actualizar
  [ -f "$DIR/alertas.db" ] && cp "$DIR/alertas.db" /tmp/alertas.db.bak
  git -C "$DIR" checkout -- alertas.db 2>/dev/null || true
  git -C "$DIR" pull --ff-only
  [ -f /tmp/alertas.db.bak ] && cp /tmp/alertas.db.bak "$DIR/alertas.db"
else
  git clone https://github.com/kr0zap/bot_camaras.git "$DIR"
fi

echo "==> Entorno de Python"
python3 -m venv "$DIR/.venv"
"$DIR/.venv/bin/pip" install -q --upgrade pip
"$DIR/.venv/bin/pip" install -q -r "$DIR/requirements.txt"

if [ ! -f "$DIR/config.json" ]; then
  echo "==> Creando config.json (pega tus claves)"
  read -rp "TELEGRAM_TOKEN: " TG </dev/tty
  read -rp "GROQ_API_KEY: " GQ </dev/tty
  cat > "$DIR/config.json" <<EOF
{
  "telegram_token": "$TG",
  "groq_api_key": "$GQ",
  "ml_client_id": "PEGAR_CLIENT_ID",
  "ml_client_secret": "PEGAR_CLIENT_SECRET",
  "ebay_client_id": "PEGAR_EBAY_APP_ID",
  "ebay_client_secret": "PEGAR_EBAY_CERT_ID",
  "usd_clp": 950,
  "precio_max": 70000,
  "precio_min": 10000,
  "alertas_cada_min": 60,
  "telegram_permitidos": []
}
EOF
  chmod 600 "$DIR/config.json"
fi

echo "==> Servicio systemd (arranca solo y se reinicia si falla)"
sudo tee /etc/systemd/system/bot-camaras.service >/dev/null <<EOF
[Unit]
Description=Bot de camaras (Telegram)
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$DIR
Environment=PYTHONIOENCODING=utf-8
Environment=PYTHONUNBUFFERED=1
ExecStart=$DIR/.venv/bin/python chat.py
Restart=always
RestartSec=10

[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable bot-camaras
sudo systemctl restart bot-camaras
sleep 3
sudo systemctl --no-pager status bot-camaras | head -n 5
echo
echo "Listo. Ver el log en vivo:  journalctl -u bot-camaras -f"
echo "Actualizar a la ultima version:  bash $DIR/deploy/instalar.sh"

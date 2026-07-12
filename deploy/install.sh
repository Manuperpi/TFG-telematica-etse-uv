#!/usr/bin/env bash
#
# Instalación idempotente del agente en una máquina Linux (probado en Ubuntu).
# Ejecuta los pasos del "Manual de despliegue" del TFG. Se puede re-ejecutar sin
# efectos secundarios: no pisa el .env ni los datos del agente.
#
# Uso:   sudo ./deploy/install.sh
#
set -euo pipefail

# --- Configuración ---
APP_USER="agent"
APP_DIR="/opt/agente"
DEPLOY_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Código del agente: por defecto, la carpeta 'Agente' hermana de 'deploy/'.
SRC_DIR="${SRC_DIR:-$(cd "$DEPLOY_DIR/../Agente" && pwd)}"

log() { printf '\n>> %s\n' "$*"; }

log "1/7  Paquetes del sistema"
sudo apt-get update -qq
sudo apt-get install -y python3 python3-venv nmap iproute2 rsync

log "2/7  Usuario de servicio '$APP_USER' (sin shell de login)"
if ! id "$APP_USER" &>/dev/null; then
    sudo useradd --system --no-create-home --shell /usr/sbin/nologin "$APP_USER"
fi
sudo usermod -aG systemd-journal "$APP_USER"                     # lectura del journal
getent group docker >/dev/null && sudo usermod -aG docker "$APP_USER"

log "3/7  Código en $APP_DIR + entorno virtual"
sudo mkdir -p "$APP_DIR"
sudo rsync -a --delete \
    --exclude '.venv' --exclude '.env' --exclude '__pycache__' \
    --exclude 'workspace' --exclude 'memories' \
    "$SRC_DIR"/ "$APP_DIR"/
[ -d "$APP_DIR/.venv" ] || sudo python3 -m venv "$APP_DIR/.venv"
sudo "$APP_DIR/.venv/bin/pip" install -q -e "$APP_DIR"

log "4/7  sudoers acotado (validado con visudo)"
sudo install -m 0440 -o root -g root "$DEPLOY_DIR/sudoers-agent" /etc/sudoers.d/agent
sudo visudo -cf /etc/sudoers.d/agent

log "5/7  Contenedor de Kroki (renderizado de diagramas)"
sudo docker compose -f "$DEPLOY_DIR/docker-compose.yml" up -d

log "6/7  Fichero .env (permisos 600; no se sobrescribe si ya existe)"
if [ ! -f "$APP_DIR/.env" ]; then
    sudo cp "$SRC_DIR/.env.example" "$APP_DIR/.env"
    sudo chmod 600 "$APP_DIR/.env"
    echo "   AVISO: edita $APP_DIR/.env con tus claves antes de arrancar."
fi

log "7/7  Unidad systemd 'agente' (arranque automático + reinicio ante fallo)"
sudo install -m 0644 -o root -g root "$DEPLOY_DIR/agente.service" /etc/systemd/system/agente.service
sudo chown -R "$APP_USER":"$APP_USER" "$APP_DIR"
sudo systemctl daemon-reload
sudo systemctl enable --now agente

log "Instalación completada. Estado del servicio:"
sudo systemctl --no-pager status agente | head -n 5

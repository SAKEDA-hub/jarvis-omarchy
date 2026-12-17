#!/usr/bin/env bash
set -euo pipefail

# ==============================================================================
#  J.A.R.V.I.S. — Установщик для Omarchy Linux (Arch Linux + Hyprland / Wayland)
#  Лёгкая сборка БЕЗ PyTorch (Silero ONNX VAD + faster-whisper + Piper ONNX)
# ==============================================================================

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$PROJECT_DIR"

echo "=== [1/5] Проверка системных пакетов Omarchy / Arch ==="
PKGS=(
  python
  uv
  portaudio
  grim
  wl-clipboard
  wtype
  qt6-wayland
  fd
)
sudo pacman -S --needed --noconfirm "${PKGS[@]}"

echo "=== [2/5] Создание лёгкого .venv (Python 3.12, без PyTorch) ==="
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python -r requirements.txt
uv pip install --python .venv/bin/python --no-deps silero-vad

echo "=== [3/5] Загрузка офлайн русского голоса Piper (ru_RU-dmitri-medium, 60 МБ) ==="
.venv/bin/python scripts/download_piper_voice.py --voice ru_RU-dmitri-medium

echo "=== [4/5] Подготовка .env ==="
if [ ! -f .env ]; then
  cp .env.example .env
  chmod 600 .env
  echo "[!] Создан .env из шаблона — впишите ваш GEMINI_API_KEY (и опционально GROQ_API_KEY / TELEGRAM_BOT_TOKEN)."
fi

echo "=== [5/5] Права на скрипты и ярлык приложения (.desktop) ==="
chmod +x "$PROJECT_DIR/start_jarvis.sh" "$PROJECT_DIR/scripts/jarvis" "$PROJECT_DIR/scripts/jarvis-ctl" "$PROJECT_DIR/run_jarvis_desktop.py" "$PROJECT_DIR/run_jarvis.py"

mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/applications/jarvis.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=J.A.R.V.I.S.
Comment=Персональный голосовой AI-ассистент для Omarchy Linux
Exec=$PROJECT_DIR/scripts/jarvis hud
Icon=$PROJECT_DIR/assets/jarvis_icon.png
Terminal=false
Categories=Utility;System;
StartupWMClass=J.A.R.V.I.S.
EOF

echo ""
echo "=================================================================="
echo "  ГОТОВО! J.A.R.V.I.S. установлен для Omarchy Linux."
echo "  1. Заполните ключи:  nvim $PROJECT_DIR/.env"
echo "  2. Запуск HUD:       $PROJECT_DIR/scripts/jarvis hud"
echo "  3. Запуск в фоне:    $PROJECT_DIR/scripts/jarvis daemon-bg"
echo "=================================================================="

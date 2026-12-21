#!/usr/bin/env bash
# One-command setup helper for connecting an Omarchy Linux desktop PC (with local Qwen 4)
# to the J.A.R.V.I.S. Multi-Device Mesh (Laptop <-> PC <-> PhoneBox).
#
# Usage:
#   bash scripts/setup_qwen_pc.sh
#   bash scripts/setup_qwen_pc.sh --model qwen4 --node-id pc --node-name "Основной ПК"
#   bash scripts/setup_qwen_pc.sh --token "<shared_mesh_token>" --expose-ollama

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${PROJECT_DIR}/.venv/bin/python"
if [[ ! -x "${PYTHON_BIN}" ]]; then
  PYTHON_BIN="$(command -v python3)"
fi

NODE_ID="pc"
NODE_NAME="Основной ПК"
QWEN_MODEL=""
QWEN_URL=""
MESH_TOKEN=""
EXPOSE_OLLAMA=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --node-id) NODE_ID="$2"; shift 2 ;;
    --node-name) NODE_NAME="$2"; shift 2 ;;
    --model) QWEN_MODEL="$2"; shift 2 ;;
    --qwen-url) QWEN_URL="$2"; shift 2 ;;
    --token) MESH_TOKEN="$2"; shift 2 ;;
    --expose-ollama) EXPOSE_OLLAMA=1; shift ;;
    -h|--help)
      sed -n '2,10p' "$0"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

echo "================================================================"
echo "  J.A.R.V.I.S. — Настройка узла Omarchy PC + Локальный Qwen 4"
echo "================================================================"

# 1. Detect GPU
if command -v nvidia-smi >/dev/null 2>&1; then
  GPU_INFO="$(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null | head -n 1 || true)"
  echo "[GPU] NVIDIA: ${GPU_INFO:-обнаружена}"
elif ls /sys/class/drm/card*/device/gpu_busy_percent >/dev/null 2>&1; then
  echo "[GPU] AMD / DRM обнаружена"
else
  echo "[GPU] Дискретная GPU не обнаружена (возможен запуск на CPU)"
fi

# 2. Detect LAN IP
LAN_IP="$("${PYTHON_BIN}" -c '
import sys
sys.path.insert(0, "'"${PROJECT_DIR}"'")
from jarvis.core.local_llm_setup import get_lan_ip
print(get_lan_ip())
' 2>/dev/null || echo "127.0.0.1")"
echo "[LAN] IP этого компьютера: ${LAN_IP}"

# 3. Optional: expose Ollama on 0.0.0.0:11434 + keep VRAM warm for 30m
if [[ "${EXPOSE_OLLAMA}" -eq 1 ]]; then
  if command -v ollama >/dev/null 2>&1; then
    echo "[OLLAMA] Настраиваю доступ по LAN (0.0.0.0:11434) и OLLAMA_KEEP_ALIVE=30m..."
    sudo mkdir -p /etc/systemd/system/ollama.service.d
    sudo tee /etc/systemd/system/ollama.service.d/jarvis-lan.conf >/dev/null <<'EOF'
[Service]
Environment="OLLAMA_HOST=0.0.0.0:11434"
Environment="OLLAMA_KEEP_ALIVE=30m"
Environment="OLLAMA_FLASH_ATTENTION=1"
EOF
    sudo systemctl daemon-reload
    sudo systemctl enable --now ollama.service
    echo "[OLLAMA] Сервис перезапущен и слушает 0.0.0.0:11434"
  else
    echo "[OLLAMA] Команда ollama не найдена. Установите Ollama или запустите llama-server --host 0.0.0.0 --port 8080."
  fi
fi

# 4. Auto-detect local LLM server & configure config.yaml + .env
"${PYTHON_BIN}" - <<PY
import asyncio
import sys
from pathlib import Path

project = Path("${PROJECT_DIR}")
sys.path.insert(0, str(project))

from jarvis.config import AIProviderConfig, load_settings, save_settings, upsert_env_secret
from jarvis.core.local_llm_setup import discover_local_llm_servers

async def configure():
    s = load_settings()
    s.node.id = "${NODE_ID}".strip() or "pc"
    s.node.name = "${NODE_NAME}".strip() or "Основной ПК"
    s.node.role = "node"
    s.node.sync_theme_to_peers = True
    s.node.sync_memory_to_peers = True

    token = "${MESH_TOKEN}".strip()
    if token:
        upsert_env_secret("JARVIS_MESH_TOKEN", token)
        print("[MESH] JARVIS_MESH_TOKEN сохранён в .env (chmod 600)")

    found = await discover_local_llm_servers(extra_hosts=[])
    chosen_url = "${QWEN_URL}".strip()
    chosen_model = "${QWEN_MODEL}".strip()
    chosen_vision = ""
    engine = "Local Qwen 4"

    if found:
        best = found[0]
        engine = best["engine"]
        if not chosen_url:
            chosen_url = best["base_url"]
        if not chosen_model:
            chosen_model = best.get("recommended_model") or "qwen4"
        chosen_vision = best.get("recommended_vision_model") or ""
        print(f"[LLM] Найден {engine}: {best['base_url']} ({best['latency_ms']} мс), модель: {chosen_model}")
    else:
        if not chosen_url:
            chosen_url = "http://127.0.0.1:11434/v1"
        if not chosen_model:
            chosen_model = "qwen4"
        print(f"[LLM] Локальный сервер пока не запущен — подготовлен слот {chosen_url} ({chosen_model})")

    s.local_llm.enabled = True
    s.local_llm.provider_name = f"Qwen 4 ({engine})"
    s.local_llm.base_url = chosen_url
    s.local_llm.model = chosen_model
    s.local_llm.vision_model = chosen_vision
    s.local_llm.disable_thinking = True

    entry = AIProviderConfig(
        id="qwen4_local",
        name=f"Qwen 4 ({engine})",
        kind="openai_compatible",
        base_url=chosen_url,
        model=chosen_model,
        vision_model=chosen_vision,
        api_key_env="LOCAL_LLM_API_KEY",
        enabled=True,
        priority=1,
        disable_thinking=True,
    )
    providers = [p for p in s.llm.providers if p.id != "qwen4_local"]
    providers.insert(0, entry)
    s.llm.providers = providers
    s.llm.active_provider_id = "auto"
    save_settings(s)
    print(f"[CONFIG] Узел '{s.node.name}' (id={s.node.id}) и слот qwen4_local сохранены в config.yaml")

asyncio.run(configure())
PY

# 5. Install and enable jarvis-phonebox.service for this user
SERVICE_DIR="${HOME}/.config/systemd/user"
SERVICE_FILE="${SERVICE_DIR}/jarvis-phonebox.service"
mkdir -p "${SERVICE_DIR}"
sed "s|/home/sakeda/jarvis-omarchy|${PROJECT_DIR}|g" \
  "${PROJECT_DIR}/systemd/jarvis-phonebox.service.example" > "${SERVICE_FILE}"

systemctl --user daemon-reload
systemctl --user enable --now jarvis-phonebox.service || true

echo ""
echo "================================================================"
echo "  ГОТОВО! Данные для подключения с ноутбука и PhoneBox:"
echo "  • Mesh-адрес этого ПК:  http://${LAN_IP}:8777"
echo "  • Qwen 4 API (Ollama):  http://${LAN_IP}:11434/v1"
echo "  • Токен узла:           ~/.config/jarvis-phonebox/token"
echo ""
echo "  На ноутбуке / в PhoneBox:"
echo "  1) Откройте плашку УЗЛЫ -> нажмите СКАНИРОВАТЬ (UDP 8778) -> Подключить"
echo "  2) Откройте плашку ИИ / API -> нажмите НАЙТИ QWEN -> Подключить"
echo ""
echo "  Если Ollama ещё не открыта для сети LAN, выполните:"
echo "    bash scripts/setup_qwen_pc.sh --expose-ollama"
echo "================================================================"

# J.A.R.V.I.S. + PhoneBox + Omarchy Linux — Полный системный конфиг и инструкция для AI-агента (будущий ПК)

> **Назначение документа:** машиночитаемый и человекопонятный «мастер-чертёж» всей текущей системы пользователя (ноутбук Omarchy Linux + PhoneBox + J.A.R.V.I.S. + Dynamic Island) и пошаговое руководство по развёртыванию и связыванию **будущего основного ПК на Omarchy Linux с локальным Qwen 4**.
>
> **Репозиторий:** `https://github.com/SAKEDA-hub/jarvis-omarchy` (ветка `main`, точка отката `rollback/pre-unified-stark`).
>
> **Безопасность:** в этом файле **нет реальных секретов, API-ключей и токенов**. Все секреты хранятся строго локально в `~/jarvis-omarchy/.env` (`chmod 600`) и `~/.config/jarvis-phonebox/token` (`chmod 600`).

---

## 1. Паспорт текущей системы (Ноутбук — узел `laptop`)

| Параметр | Текущее значение |
|---|---|
| ОС | **Omarchy Linux** (Arch Linux + Hyprland / Wayland), kernel `7.2.15-1-omarchy` |
| Композитор | **Hyprland 0.56.2** (конфигурация в Lua: `~/.config/hypr/*.lua`) |
| Экран | `eDP-1`, `1920×1200 @ 60Hz`, масштаб `1.6x` |
| Процессор / ОЗУ / GPU | `Intel Core i5-13420H` · `15 GiB RAM` · `Intel Raptor Lake-P UHD Graphics` |
| Звук | `PipeWire 1.6.9` (`pipewire-pulse`, `wpctl`, `playerctl`) |
| Python окружение | `~/jarvis-omarchy/.venv/bin/python` (`Python 3.12.16`, без PyTorch — ONNX Runtime + C++ `faster-whisper`) |
| LAN-адрес ноутбука | `192.168.1.151` (в локальной сети Wi-Fi/LAN; может меняться по DHCP) |
| Идентификатор узла Mesh | `node.id: laptop`, `node.name: Ноутбук`, `node.role: hub` |
| Порты на ноутбуке | `8777/TCP` (J.A.R.V.I.S. Bridge + Mesh), `8778/UDP` (LAN Auto-Discovery), `8765/TCP` (PhoneBox localhost), `8766/TCP` (PhoneBox LAN HTTPS) |
| IPC голоса / Dynamic Island | Unix socket `$XDG_RUNTIME_DIR/jarvis.ipc`, JSON состояния `$XDG_RUNTIME_DIR/jarvis-island.json` |
| Единая тема (источник истины) | `~/.config/jarvis-phonebox/theme.json` |
| Резервные копии конфигов | `~/.config/jarvis-phonebox/backups/pre-unified-20261221-231811/` |

---

## 2. Неприкосновенные архитектурные правила (Invariants для AI-агента)

При любых правках и настройках на ноутбуке и будущем ПК **обязательно соблюдать**:

1. **Никаких смайликов (emoji)** в интерфейсах PhoneBox HUD (`jarvis/phonebox_bridge/index.html`) и Desktop HUD (`jarvis/ui/hud_window.py`) — строгий футуристичный минимализм Stark.
2. **Чат скрыт по умолчанию** (`ui.chat_open_by_default: false`) на всех устройствах и раскрывается только по нажатию плашки **`ЧАТ`** (`Ctrl+L` на ПК).
3. **Независимость голосового ввода телефона:**
   - В PhoneBox на вкладке `jarvis` **обязательно сохранять** пару виджетов:
     - `jarvis-mic` (`type: "ha-voice"`, `x:0, y:0, w:2, h:6`, `language: "ru-RU"`, `control: true`, `tts: false`) — слушает микрофон телефона и отправляет текст в `POST http://127.0.0.1:8777/api/conversation/process`.
     - `jarvis-panel` (`type: "html"`, `x:2, y:0, w:10, h:6`, `url: "http://<LAN_IP>:8777/?token=<TOKEN>"`, `transparent: true`, `swipe: false`) — отображает HUD и автоматически воспроизводит WAV-ответ на телефоне.
   - **НЕ привязывать** нажатие на Arc Reactor в PhoneBox к `/api/listen` (микрофону ноутбука) и **НЕ возвращать** поле `voice` ноутбука в `/api/state`.
4. **Полная перекраска PhoneBox в реальном времени:**
   - **НЕ использовать** встроенную тему PhoneBox `"terminal"` (она жёстко фиксирует зелёный цвет `#33ff66`).
   - Использовать только акцентные темы: `depth`, `amoled`, `midnight`, `slate`, `default` + заполнять все поля `display.appearance` (`textColor`, `elementColor`, `controlColor`, `controlFill`, `sliderColor`, `sliderFill`).
5. **Hyprland / Omarchy правила:**
   - Редактировать только `~/.config/hypr/*.lua` (никогда `/usr/share/omarchy/`).
   - Для класса `^jarvis$` **не задавать** жёсткий `size = { ... }` — иначе ломается нативный `showFullScreen()` (`F11` / кнопка `ЭКРАН`).
   - Всегда проверять после правки Hyprland: `hyprctl reload && hyprctl configerrors`.
6. **Безопасность:**
   - Никогда не записывать API-ключи и токены в `config.yaml`, `docs/*` или Git — только в локальный `.env` (`chmod 600`) и `~/.config/jarvis-phonebox/token` (`chmod 600`).
   - UDP автопоиск (`8778/UDP`) передаёт только метаданные узла и никогда не передаёт токены.
7. **Автономность ноутбука:**
   - Ноутбук обязан продолжать мгновенно работать через облачный резерв (`Gemini / Groq`), когда основной ПК с Qwen 4 выключен или не в сети.

---

## 3. Точная конфигурация J.A.R.V.I.S. (`config.yaml` и `.env`)

### 3.1. Текущий `~/jarvis-omarchy/config.yaml` (на ноутбуке)

```yaml
assistant:
  name: Д.Ж.А.Р.В.И.С.
  language: ru
  use_sir: true
  user_title: сэр
  wake_words: [джарвис, jarvis]
  require_wake_word: true
  conversation_window_sec: 8
  wake_reply: Слушаю, сэр.
  max_history_messages: 8
  max_tool_steps: 10
ui:
  theme: mark7                  # mark7 | hulkbuster | stealth | violet | crimson | frost | custom
  opacity: 94
  always_on_top: false
  target_fps: 30
  chat_open_by_default: false   # Чат закрыт при открытии
llm:
  tier1_provider: gemini
  active_provider_id: auto      # auto = выбор по priority (P1 -> P20) с мгновенным авто-резервом
  groq_fast_model: openai/gpt-oss-120b
  groq_router_model: openai/gpt-oss-120b
  gemini_fast_model: gemini-3.5-flash-lite
  tier2_model: gemini-3.5-flash-lite
  vision_model: gemini-3.5-flash-lite
  gemini_vertexai: 'false'
  temperature: 0.25
  providers:
    - id: gemini_cloud
      name: Gemini Cloud
      kind: gemini
      base_url: ''
      model: gemini-3.5-flash-lite
      vision_model: gemini-3.5-flash-lite
      api_key_env: GEMINI_API_KEY
      enabled: true
      priority: 20
      disable_thinking: false
local_llm:
  enabled: false                # На ПК с Qwen 4 -> true; на ноутбуке -> true после указания IP ПК
  provider_name: Qwen 4 Local
  base_url: ''                  # На ПК: http://127.0.0.1:11434/v1 | На ноутбуке: http://<IP_ПК>:11434/v1
  model: qwen4                  # Реальное имя тега модели (напр. qwen4, qwen4:32b, qwen3:32b)
  vision_model: ''              # Опционально локальная VL-модель (напр. qwen4-vl)
  timeout_sec: 45.0
  connect_timeout_sec: 2.0
  health_ttl_sec: 15.0
  fallback_to_cloud: true
  disable_thinking: true
node:
  id: laptop                    # На будущем ПК -> pc
  name: Ноутбук                 # На будущем ПК -> Основной ПК
  role: hub                     # На будущем ПК -> node
  port: 8777
  default_target: local
  sync_theme_to_peers: true
  sync_memory_to_peers: true
  peers: []                     # Добавляется автоматически кнопкой СКАНИРОВАТЬ или вручную
stt:
  backend: local                # local (faster-whisper C++) | groq
  model: base                   # tiny | base | small
  language: ru
  device: auto
  compute_type: auto
  post_speech_silence_sec: 0.32
  vad_threshold: 0.5
  barge_in: false
  beam_size: 1
tts:
  engine: piper                 # piper (офлайн ONNX ~140 мс) | edge (облако)
  edge:
    voice: ru-RU-DmitryNeural
    pitch: -6Hz
    rate: +12%
    volume: +0%
  piper:
    model_name: ru_RU-dmitri-medium
    model_path: models/piper/ru_RU-dmitri-medium.onnx
    config_path: models/piper/ru_RU-dmitri-medium.onnx.json
    length_scale: 0.9
    noise_scale: 0.55
    noise_w: 0.7
browser:
  headless: false
  cdp_url: http://127.0.0.1:9222
  executable_path: ''
  default_timeout_ms: 12000
safety:
  confirmation_timeout_sec: 45
  confirm_words: [подтверждаю, да, разрешаю, выполняй, ок, confirm]
  cancel_words: [отмена, нет, стой, отбой, cancel]
memory:
  db_path: data/jarvis_memory.db
telegram:
  enabled: true
  reply_with_voice_to_voice: true
  send_typing_action: true
logging:
  level: INFO
  file_path: logs/jarvis.log
```

### 3.2. Переменные окружения (`~/jarvis-omarchy/.env`, `chmod 600`)

```env
# Облачные резервные провайдеры (устанавливаются пользователем локально)
GEMINI_API_KEY=<SET_LOCALLY>
GROQ_API_KEY=<SET_LOCALLY>

# Локальный Qwen 4 (опционально — можно настраивать через config.yaml / UI)
LOCAL_LLM_ENABLED=false
LOCAL_LLM_BASE_URL=
LOCAL_LLM_MODEL=qwen4
LOCAL_LLM_VISION_MODEL=
LOCAL_LLM_API_KEY=

# Общий секрет для Mesh между Ноутбуком и Основным ПК (одинаковый на обеих машинах!)
JARVIS_MESH_TOKEN=<SAME_RANDOM_SECRET_ON_LAPTOP_AND_PC>

# Telegram-мост (опционально)
TELEGRAM_BOT_TOKEN=<SET_LOCALLY>
TELEGRAM_USER_ID=<SET_LOCALLY>

# Любые дополнительные AI API (создаются автоматически через UI ИИ / API):
# AI_API_KEY_<PROVIDER_ID>=<SECRET>
```

---

## 4. Конфигурация Hyprland (Omarchy Lua)

### 4.1. `~/.config/hypr/hyprland.lua` (правило окна HUD)
```lua
-- J.A.R.V.I.S. Holographic Desktop HUD (floating, centered, resizable & native fullscreen)
o.window({ class = "^jarvis$" }, {
  float = true,
  center = true,
  border_size = 0,
})
```

### 4.2. `~/.config/hypr/bindings.lua` (горячие клавиши)
```lua
-- J.A.R.V.I.S. Assistant global hotkeys (keeps Omarchy default SUPER+J untouched)
o.bind("SUPER + ALT + J", "J.A.R.V.I.S. Voice", "/home/<USER>/jarvis-omarchy/scripts/jarvis-ctl ptt")
o.bind("SUPER + SHIFT + J", "J.A.R.V.I.S. HUD", "/home/<USER>/jarvis-omarchy/scripts/jarvis toggle")
o.bind("SUPER + CTRL + J", "J.A.R.V.I.S. Stop", "/home/<USER>/jarvis-omarchy/scripts/jarvis-ctl stop")
o.bind("SUPER + CTRL + SHIFT + J", "J.A.R.V.I.S. Shutdown", "/home/<USER>/jarvis-omarchy/scripts/jarvis-ctl shutdown")
```

### 4.3. `~/.config/hypr/autostart.lua`
```lua
o.launch_on_start("/home/<USER>/jarvis-omarchy/scripts/jarvis daemon-bg")
```

---

## 5. Systemd-сервисы и Omarchy Dynamic Island

### 5.1. `~/.config/systemd/user/jarvis-phonebox.service`
```ini
[Unit]
Description=J.A.R.V.I.S. PhoneBox & Multi-Device Mesh Bridge
After=graphical-session.target phonebox.service
PartOf=graphical-session.target

[Service]
WorkingDirectory=%h/jarvis-omarchy
ExecStart=%h/jarvis-omarchy/.venv/bin/python %h/jarvis-omarchy/jarvis/phonebox_bridge/server.py
Restart=on-failure
RestartSec=3

[Install]
WantedBy=graphical-session.target
```

Команды активации:
```bash
systemctl --user daemon-reload
systemctl --user enable --now jarvis-phonebox.service
```

### 5.2. `~/.config/systemd/user/phonebox.service` (если PhoneBox ставится и на ПК)
```ini
[Unit]
Description=PhoneBox agent (desk panel for an Android phone)
After=graphical-session.target
PartOf=graphical-session.target

[Service]
ExecStart="%h/.local/share/PhoneBox/app/PhoneBoxAgent"
Restart=on-failure
RestartSec=5
Environment="XDG_DATA_HOME=%h/.local/share"
Environment="XDG_CONFIG_HOME=%h/.config"

[Install]
WantedBy=graphical-session.target
```

### 5.3. Вкладка J.A.R.V.I.S. в Omarchy Dynamic Island
Файлы из `~/jarvis-omarchy/omarchy-dynamic-island/` копируются в `~/.config/omarchy/plugins/io.github.ofa14-prog.dynamic-island/`:
- `pages/JarvisPage.qml`
- `components/JarvisReactor.qml`
- `services/JarvisService.qml`

Затем обновить плагины: `omarchy-shell shell rescanPlugins`.

---

## 6. Точная конфигурация PhoneBox (`~/.config/PhoneBox/config.json`)

Все токены ниже заменены на плейсхолдеры. Реальный токен берётся из `~/.config/jarvis-phonebox/token` (создаётся автоматически при первом запуске `server.py`).

### 6.1. Сетевые параметры и Home Assistant-мост к Джарвису
```json
{
  "port": 8765,
  "lan": {
    "enabled": true,
    "port": 8766
  },
  "homeAssistant": {
    "url": "http://127.0.0.1:8777",
    "token": "<CONTENTS_OF_~/.config/jarvis-phonebox/token>"
  }
}
```
> **Как работает голос телефона:** виджет `ha-voice` (`jarvis-mic`) распознаёт речь на Android и через `PhoneBoxAgent` отправляет POST на `homeAssistant.url + "/api/conversation/process"` с заголовком `Authorization: Bearer <token>`. Мост `server.py` выполняет команду в `JarvisCore`, синтезирует ответ в WAV (Piper ONNX или кино-фраза из `assets/jarvis_voice_pack/`), и панель `jarvis-panel` воспроизводит его прямо на телефоне.

### 6.2. Единый стиль (`display` — автоматически синхронизируется `theme_sync.py`)
```json
{
  "display": {
    "theme": "depth",
    "accent": "#29d3ff",
    "fontStyle": "mono",
    "artTint": false,
    "orientation": "landscape",
    "appearance": {
      "style": "cards",
      "font": "mono",
      "border": true,
      "textColor": "#cff3fc",
      "elementColor": "#29d3ff",
      "controlColor": "#29d3ff",
      "controlFill": 22,
      "sliderColor": "#29d3ff",
      "sliderFill": 90
    }
  }
}
```

### 6.3. Раскладка страниц PhoneBox (12×6 сетка, landscape)

| Страница (`id`) | Виджеты (`id`, `type`, `x,y,w,h`) | Примечание |
|---|---|---|
| `home` (`Home`) | `stark-home` (`html`, `0,0,12,6`, `transparent: true`, `swipe: true`) | HTML генерируется и перекрашивается `theme_sync.py` |
| `jarvis` (`J.A.R.V.I.S.`) | `jarvis-mic` (`ha-voice`, `0,0,2,6`, `language: "ru-RU"`, `control: true`, `tts: false`) + `jarvis-panel` (`html`, `2,0,10,6`, `url: "http://<LAN_IP>:8777/?token=<TOKEN>"`, `transparent: true`, `swipe: false`) | **Критически важная пара:** микрофон телефона + минималистичный HUD |
| `ai` (`AI quotas`) | `quotas` (`quotas`, `0,0,12,6`) | Квоты AI |
| `work` (`Sessions`) | `sessions` (`0,0,7,6`) + `github` (`7,0,5,6`) | Сессии и GitHub |
| `system` (`System`) | `chart` CPU (`0,0,6,3`), GPU (`6,0,6,3`), `meters` (`0,3,6,3`), net (`6,3,6,3`) | Живая телеметрия |
| `procs` (`Processes`) | `processes` (`0,0,12,6`) | Процессы |
| `deck` (`Shortcuts`) | `shortcuts` (`0,0,12,6`, `columns: 4`) | Все плитки автоматически перекрашиваются `theme_sync.py` |
| `music`, `focus`, `world` | Медиа, Pomodoro/заметки, часы/погода/календарь | Стандартные страницы PhoneBox |

---

## 7. Пошаговая инструкция для AI-агента: развёртывание на будущем Omarchy PC с локальным Qwen 4

Выполняйте шаги строго по порядку на новом основном ПК с Omarchy Linux:

### Шаг 1. Клонирование и базовая установка J.A.R.V.I.S.
```bash
git clone https://github.com/SAKEDA-hub/jarvis-omarchy.git ~/jarvis-omarchy
cd ~/jarvis-omarchy
chmod +x install_omarchy.sh scripts/setup_qwen_pc.sh
./install_omarchy.sh
```
Дополнительно:
- Убедитесь, что скачан офлайн-голос Piper: `.venv/bin/python scripts/download_piper_voice.py` (файл `models/piper/ru_RU-dmitri-medium.onnx`).
- При необходимости скопируйте `assets/jarvis_voice_pack/` с ноутбука (не хранится в Git).
- Заполните `~/jarvis-omarchy/.env` (`chmod 600`) — обязательно укажите одинаковый `JARVIS_MESH_TOKEN` на ноутбуке и на основном ПК!

### Шаг 2. Установка и запуск локального Qwen 4 (выбрать один движок)

#### Вариант A (рекомендуемый — Ollama):
```bash
# Установка Ollama на Arch / Omarchy
yay -S --noconfirm ollama   # или ollama-cuda / ollama-rocm под GPU
# Загрузка модели Qwen 4 (замените тег на актуальный после релиза Qwen 4)
ollama pull qwen4
```
Открыть Ollama по локальной сети LAN (`0.0.0.0:11434`) и держать веса в VRAM 30 минут:
```bash
bash ~/jarvis-omarchy/scripts/setup_qwen_pc.sh --expose-ollama --node-id pc --node-name "Основной ПК" --token "<ОБЩИЙ_JARVIS_MESH_TOKEN>"
```

#### Вариант B (`llama-server` / llama.cpp или vLLM):
```bash
# Пример llama-server (OpenAI-совместимый API на порту 8080, с tool-calling):
llama-server -m /path/to/qwen4.gguf --host 0.0.0.0 --port 8080 --jinja -ngl 99 -c 32768
# Затем привязать к Jarvis:
bash ~/jarvis-omarchy/scripts/setup_qwen_pc.sh --qwen-url "http://127.0.0.1:8080/v1" --model "qwen4" --node-id pc --node-name "Основной ПК" --token "<ОБЩИЙ_JARVIS_MESH_TOKEN>"
```

### Шаг 3. Настройка брандмауэра (UFW) на ПК и ноутбуке
Откройте порты **только внутри домашней локальной подсети** (например `192.168.1.0/24`):
```bash
sudo ufw allow from 192.168.1.0/24 to any port 8777 proto tcp comment "Jarvis PhoneBox & Mesh"
sudo ufw allow from 192.168.1.0/24 to any port 8778 proto udp comment "Jarvis Mesh LAN Discovery"
sudo ufw allow from 192.168.1.0/24 to any port 11434 proto tcp comment "Ollama Local Qwen 4"
# Если используется llama-server (8080) или vLLM (8000):
# sudo ufw allow from 192.168.1.0/24 to any port 8080 proto tcp comment "llama.cpp Qwen 4"
```

### Шаг 4. Установка Dynamic Island, PhoneBoxAgent, Hyprland и автозапуска на ПК
1. **Правило окна HUD** — добавить `o.window({ class = "^jarvis$" }, { float = true, center = true, border_size = 0 })` в `~/.config/hypr/hyprland.lua`.
2. **Горячие клавиши** — добавить 4 бинда из раздела 4.2 в `~/.config/hypr/bindings.lua` (подставив фактический `$HOME`).
3. **Автозапуск** — добавить `o.launch_on_start("$HOME/jarvis-omarchy/scripts/jarvis daemon-bg")` в `~/.config/hypr/autostart.lua`.
4. **Проверка Hyprland:** `hyprctl reload && hyprctl configerrors` (вывод должен быть пустым).
5. **Omarchy Dynamic Island (автоматическая установка, если ещё не стоит):**
   ```bash
   DI_DIR="$HOME/.config/omarchy/plugins/io.github.ofa14-prog.dynamic-island"
   if [ ! -d "$DI_DIR" ]; then
     mkdir -p "$HOME/.config/omarchy/plugins"
     git clone https://github.com/ofa14-prog/omarchy-dynamic-island.git "$DI_DIR"
   fi
   cp ~/jarvis-omarchy/omarchy-dynamic-island/pages/JarvisPage.qml "$DI_DIR/pages/"
   cp ~/jarvis-omarchy/omarchy-dynamic-island/components/JarvisReactor.qml "$DI_DIR/components/"
   cp ~/jarvis-omarchy/omarchy-dynamic-island/services/JarvisService.qml "$DI_DIR/services/"
   omarchy-shell shell rescanPlugins
   ```
6. **PhoneBoxAgent на ПК (опционально, если нужен отдельный агент PhoneBox прямо на ПК):**
   - **Важно:** для управления **сразу и ноутбуком, и ПК** с телефона устанавливать `PhoneBoxAgent` на ПК **не обязательно** — телефон может быть подключён к ноутбуку, а ноутбук передаст команды на ПК по LAN Mesh (`:8777`).
   - Если же нужно подключать телефон напрямую и к ПК:
     1. Проверить наличие `~/.local/share/PhoneBox/app/PhoneBoxAgent`.
     2. Если файла нет — установить PhoneBoxAgent тем же способом, как на ноутбуке (или скопировать папку `~/.local/share/PhoneBox/app/` с ноутбука по `scp`/`rsync`).
     3. Создать `~/.config/systemd/user/phonebox.service` из раздела 5.2 и включить: `systemctl --user daemon-reload && systemctl --user enable --now phonebox.service`.
     4. Настроить `~/.config/PhoneBox/config.json` (раздел 6), указав токен из `~/.config/jarvis-phonebox/token` и пару виджетов `jarvis-mic` (`2×6`) + `jarvis-panel` (`10×6`).

### Шаг 5. Сопряжение Ноутбук ↔ Основной ПК ↔ PhoneBox (за 30 секунд)
1. **Единый токен:** прописать одинаковый `JARVIS_MESH_TOKEN` в `.env` на ноутбуке и на ПК, затем перезапустить `systemctl --user restart jarvis-phonebox.service` на обеих машинах.
2. **Опциональные локальные файлы (не хранятся в Git):**
   - При желании скопировать `~/jarvis-omarchy/assets/jarvis_voice_pack/` с ноутбука на ПК для кино-фраз.
   - Перенести нужные облачные ключи (`GEMINI_API_KEY`, `GROQ_API_KEY`) в `.env` на ПК как авто-резерв.
3. **На ноутбуке (или прямо с телефона в PhoneBox):**
   - Открыть плашку **`УЗЛЫ`** -> нажать **`СКАНИРОВАТЬ`** -> на найденном **`Основной ПК`** нажать **`Подключить`** (алиасы: `пк, комп, компьютер, pc`).
   - Открыть плашку **`ИИ / API`** -> нажать **`НАЙТИ QWEN`** -> на найденном сервере ПК нажать **`Подключить`** (автоматически поставит `P1` и сохранит Gemini как авто-резерв `P20`).
   - Нажать **`ПРОГРЕТЬ VRAM`** -> убедиться в ответе `VRAM прогрет`.
4. **На основном ПК (чтобы ПК мог управлять ноутбуком):**
   - Открыть плашку **`УЗЛЫ`** -> **`СКАН LAN`** -> подключить **`Ноутбук`** (`id: laptop`, алиасы: `ноут, ноутбук, laptop`).

---

## 7.5. Готовый промпт для вставки в AI-чат на новом ПК

Скопируй и отправь этот блок нейросети на будущем ПК с Omarchy Linux:

```text
Настрой на этом ПК (Omarchy Linux) полную экосистему J.A.R.V.I.S. + Dynamic Island + локальный Qwen 4 + связь с моим ноутбуком и PhoneBox строго по инструкции из репозитория:
https://github.com/SAKEDA-hub/jarvis-omarchy (файл docs/AI_SYSTEM_BLUEPRINT.md).

Что сделать по порядку:
1. Склонируй репозиторий в ~/jarvis-omarchy и запусти ./install_omarchy.sh.
2. Проверь наличие локального Qwen 4 (Ollama или llama-server). Если Ollama установлена — запусти bash ~/jarvis-omarchy/scripts/setup_qwen_pc.sh --expose-ollama --node-id pc --node-name "Основной ПК". Если ещё нет — сначала установи Ollama или уточни у меня, какой движок/модель ставить.
3. Установи плагин Dynamic Island (если папки ~/.config/omarchy/plugins/io.github.ofa14-prog.dynamic-island нет — склонируй https://github.com/ofa14-prog/omarchy-dynamic-island.git), скопируй файлы из ~/jarvis-omarchy/omarchy-dynamic-island/ и выполни omarchy-shell shell rescanPlugins.
4. Настрой Hyprland (~/.config/hypr/hyprland.lua, bindings.lua, autostart.lua) и проверь hyprctl reload && hyprctl configerrors. НЕ задавай фиксированный size для окна ^jarvis$.
5. Если нужно подключать телефон напрямую и к этому ПК — проверь ~/.local/share/PhoneBox/app/PhoneBoxAgent (если нет, подскажи, как перенести с ноутбука), настрой ~/.config/PhoneBox/config.json с парой виджетов jarvis-mic (2×6) + jarvis-panel (10×6) и НЕ используй тему PhoneBox "terminal".
6. Открой UFW порты 8777/TCP, 8778/UDP и 11434/TCP только для локальной подсети.
7. Спроси у меня общий JARVIS_MESH_TOKEN (и при необходимости ключи GEMINI_API_KEY / GROQ_API_KEY) для записи в .env (chmod 600), никогда не коммить секреты и не используй смайлики в UI.
8. В конце прогони .venv/bin/python tests/test_unified_system.py и чек-лист из раздела 8, покажи LAN IP, адрес узла :8777 и адрес Qwen API.
```

---

## 8. Чек-лист верификации (выполнить после настройки)

```bash
cd ~/jarvis-omarchy

# 1. Автотесты всей архитектуры (темы, Qwen 4, HTTP 400 fallback, <tool_call>, Mesh, UDP discovery)
.venv/bin/python tests/test_unified_system.py

# 2. Живые сервисы
systemctl --user is-active jarvis-phonebox.service
~/jarvis-omarchy/scripts/jarvis-ctl ping
curl -s http://127.0.0.1:8777/health

# 3. Проверка Qwen 4 API (с ПК и с ноутбука)
TOKEN="$(cat ~/.config/jarvis-phonebox/token)"
curl -s -X POST -H "Authorization: Bearer ${TOKEN}" -H "Content-Type: application/json" \
  -d '{"scan_lan": true}' http://127.0.0.1:8777/api/providers/autodiscover

# 4. Проверка голосового эндпоинта PhoneBox (ha-voice)
curl -s -X POST -H "Authorization: Bearer ${TOKEN}" -H "Content-Type: application/json" \
  -d '{"text": "Который час"}' http://127.0.0.1:8777/api/conversation/process

# 5. Проверка узлов Mesh и автообнаружения
curl -s -H "Authorization: Bearer ${TOKEN}" http://127.0.0.1:8777/api/mesh/pair-info
curl -s -X POST -H "Authorization: Bearer ${TOKEN}" http://127.0.0.1:8777/api/mesh/discover

# 6. Проверка Hyprland без ошибок
hyprctl configerrors
```

---

## 9. Карта ключевых файлов репозитория для AI-агента

| Файл | Роль |
|---|---|
| `jarvis/config.py` | Pydantic-схема `config.yaml`, реестр `llm.providers`, безопасная запись секретов `upsert_env_secret()` в `.env` |
| `jarvis/core/llm.py` | Keep-Alive потоковый клиент (Qwen 4 / любые OpenAI API / Gemini / Groq), `think: false` с 400-откатом, `<tool_call>` парсер, авто-резерв |
| `jarvis/core/local_llm_setup.py` | Автопоиск Ollama/llama.cpp/vLLM/LM Studio по LAN, выбор лучшей Qwen/VL модели, прогрев VRAM |
| `jarvis/core/mesh.py` | Keep-Alive Mesh RPC, UDP LAN discovery (`8778`), фоновый heartbeat (auto-heal cooldown + theme sync), двусторонний буфер обмена и репликация заметок |
| `jarvis/core/engine.py` | Центральное ядро `JarvisCore`, T0/T1/T2 маршрутизация, wake-word, естественный роутинг команд между устройствами |
| `jarvis/core/theme_manager.py` | Единый источник стилей Stark (6 пресетов + custom HEX + 5 фонов), запись `~/.config/jarvis-phonebox/theme.json` |
| `jarvis/phonebox_bridge/server.py` | HTTP/Voice/Mesh мост (`:8777`), `/api/conversation/process`, `/api/providers/*`, `/api/mesh/*`, UDP responder + heartbeat |
| `jarvis/phonebox_bridge/index.html` | Минималистичный Stark HUD для PhoneBox (чат скрыт по умолчанию, 0 эмодзи, тач-оптимизация, 4 выдвижные шторки) |
| `jarvis/phonebox_bridge/theme_sync.py` | Живая полная перекраска PhoneBox (`depth`/`amoled`/`midnight`/`slate` + `display.appearance` + `shortcuts` + `stark-home`) и защита пары `jarvis-mic` + `jarvis-panel` |
| `jarvis/ui/hud_window.py` | Desktop HUD (Qt6, кэш фона `QPixmap`, нативный fullscreen, скрытый чат, 0 эмодзи) |
| `jarvis/ui/bridge.py` | Qt6 <-> Asyncio мост, Dynamic Island IPC, фоновый Mesh heartbeat и автопоиск |
| `tools/mesh_tools.py` | Инструменты LLM для управления устройствами, буфером обмена (push/pull), заметками и сканированием сети |
| `scripts/setup_qwen_pc.sh` | Однокомандный установщик для будущего Omarchy PC |
| `tests/test_unified_system.py` | Полный набор автотестов всей экосистемы |

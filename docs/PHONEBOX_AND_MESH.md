# PhoneBox, Локальный Qwen 4 и Multi-Device Mesh (J.A.R.V.I.S.)

Подробное руководство по единой экосистеме **J.A.R.V.I.S.**: как связаны **Desktop HUD**, **Omarchy Dynamic Island**, **PhoneBox**, будущий **ПК на Omarchy Linux с локальным Qwen 4** и **Multi-Device Mesh**.

---

## 1. Как работает связка J.A.R.V.I.S. ↔ PhoneBox

На каждом устройстве с Omarchy Linux работает HTTP/Voice/Mesh-мост `jarvis/phonebox_bridge/server.py` (порт `8777`, systemd-сервис `jarvis-phonebox.service`).

### Архитектура взаимодействия

```text
┌────────────────────┐      HTTP + Bearer Token      ┌──────────────────────────────┐
│  Смартфон          │ ◄──────────────────────────►  │  jarvis/phonebox_bridge/     │
│  (PhoneBox App)    │  • Minimal Stark HUD (/)      │  server.py (:8777)           │
│  • Экран StarkHome │  • Android Mic (/api/conv..)  │  • Единая тема (theme.json)  │
│  • Вкладка Jarvis  │  • Аудио WAV (/api/audio/..)  │  • Mesh-роутинг (/api/mesh/*)│
└────────────────────┘                               └──────────────┬───────────────┘
                                                                    │
                 ┌──────────────────────────────────────────────────┼────────────────────────────────────┐
                 ▼                                                  ▼                                    ▼
   ┌──────────────────────────┐                      ┌────────────────────────────┐      ┌────────────────────────────┐
   │  PhoneBoxAgent (:8765)   │                      │  Desktop HUD + Voice       │      │  Удалённый Omarchy PC      │
   │  ~/.config/PhoneBox/     │                      │  run_jarvis_desktop.py     │      │  • Локальный Qwen 4 API    │
   │  config.json             │                      │  + Dynamic Island QML      │      │  • Jarvis Mesh Node (:8777)│
   └──────────────────────────┘                      └────────────────────────────┘      └────────────────────────────┘
```

### Что происходит в PhoneBox

1. **Авторизация**: токен автоматически создаётся в `~/.config/jarvis-phonebox/token` (права `600`, в Git не попадает).
2. **Вкладка J.A.R.V.I.S. в PhoneBox**:
   - Виджет **`jarvis-panel`** (`type: html`) открывает `http://<IP_НОУТА_ИЛИ_ПК>:8777/?token=<TOKEN>` — минималистичную оболочку Stark HUD.
   - Виджет **`jarvis-mic`** (`type: ha-voice`) использует совместимый эндпоинт `POST /api/conversation/process` (в `PhoneBox/config.json` -> `homeAssistant.url: http://127.0.0.1:8777`), позволяя отдавать голосовые команды прямо с телефона.
   - Домашний экран **`stark-home`** (`type: html`) отображает телеметрию ПК (CPU/RAM/диск/медиа/часы/реактор) и автоматически перекрашивается под выбранный единый стиль Stark.
3. **Синхронизация истории**: `server.py` и `run_jarvis_desktop.py` используют общую базу SQLite FTS5 (`data/jarvis_memory.db`), поэтому диалоги и память синхронизированы между телефоном, ноутбуком и голосом.

### Установка systemd-сервиса PhoneBox Bridge

```bash
mkdir -p ~/.config/systemd/user
cp ~/jarvis-omarchy/systemd/jarvis-phonebox.service.example ~/.config/systemd/user/jarvis-phonebox.service
systemctl --user daemon-reload
systemctl --user enable --now jarvis-phonebox.service
systemctl --user status jarvis-phonebox.service
```

---

## 2. Минималистичная оболочка (чат закрыт по умолчанию)

Обе оболочки — **Desktop HUD** (`jarvis/ui/hud_window.py`) и **PhoneBox HUD** (`jarvis/phonebox_bridge/index.html`) — выполнены в едином минималистичном стиле Stark:

- При открытии отображается только **светящийся Arc Reactor**, статус, краткая строка последнего ответа и компактная панель плашек.
- **Чат скрыт по умолчанию** и не занимает экран.
- Нажатие на плашку **`💬 Чат`** (`Ctrl+L` на ПК) плавно раскрывает панель переписки, быстрые команды и поле ввода; повторное нажатие (или `Esc`) сворачивает её обратно.
- Если приходит новый ответ при закрытом чате, на плашке появляется индикатор (`•`).
- Баннер подтверждения опасных действий (`SafetyGate`) показывается поверх интерфейса автоматически, даже если чат свернут.

---

## 3. Единый стиль Stark на всех устройствах

Единый менеджер тем — [`jarvis/core/theme_manager.py`](../jarvis/core/theme_manager.py).

Доступны 6 пресетов Stark + произвольный HEX-цвет + 5 фонов (`hex`, `scan`, `radar`, `dots`, `clean`):

| Пресет | Название | Акцент | Фон | Оболочка PhoneBox |
|---|---|---|---|---|
| `mark7` | Mark VII | `#29d3ff` | Гекс-сетка | `terminal` |
| `hulkbuster` | Hulkbuster | `#ffb547` | Сканлайны | `terminal` |
| `stealth` | Stealth | `#34d399` | Радар | `slate` |
| `violet` | Arc Violet | `#b47aff` | Точки | `depth` |
| `crimson` | Crimson | `#ff4d5e` | Радар | `neumorphism` |
| `frost` | Cryo Ice | `#8be9ff` | Чистый | `slate` |

**Когда вы выбираете стиль в одном месте** (в PhoneBox по плашке `🎨 СТИЛЬ`, в Desktop HUD по плашке `🎨 Стиль` или в настройках PhoneBox):
1. Сохраняется атомарно в `~/.config/jarvis-phonebox/theme.json`.
2. Мгновенно перекрашивает **весь PhoneBox** (`display.theme`, `display.accent`, `textColor`, все плитки `shortcuts` и экран `stark-home` через `PUT http://127.0.0.1:8765/api/settings`).
3. Мгновенно обновляет **Desktop HUD** (палитру, реактор, фон `hex/scan/radar/dots/clean`, Status Pill).
4. Обновляет **Omarchy Dynamic Island** (`accent_hex` в `$XDG_RUNTIME_DIR/jarvis-island.json`).
5. Отправляет широковещательное обновление (`POST /api/mesh/theme`, `propagate=false`) на **все подключённые узлы ПК/ноутбука**.

---

## 4. Подключение локального Qwen 4 на Omarchy PC (с авто-резервом)

Система спроектирована так, чтобы **уже сейчас без подключённого ПК** Джарвис работал без задержек через **Gemini / Groq**, а как только вы включите ПК с локальным **Qwen 4**, он автоматически становился основным движком.

### Шаг 1. Запустите Qwen 4 на основном ПК с OpenAI-совместимым API

Подойдёт любой локальный сервер с `/v1/chat/completions` и `/v1/models`:
- **Ollama** (порт `11434`): `OLLAMA_HOST=0.0.0.0:11434 ollama serve` -> URL `http://<IP_ПК>:11434/v1`
- **llama.cpp (`llama-server`)** (порт `8080`): `--host 0.0.0.0 --port 8080` -> URL `http://<IP_ПК>:8080/v1`
- **vLLM** (порт `8000`): `--host 0.0.0.0 --port 8000` -> URL `http://<IP_ПК>:8000/v1`

### Шаг 2. Укажите API в интерфейсе или `config.yaml`

**Способ А — прямо из PhoneBox или Desktop HUD:**
1. Откройте плашку **`🖥 Узлы`** -> блок **Локальный Qwen 4 API**.
2. Введите URL (например `http://192.168.1.50:11434/v1`) и имя модели (например `qwen4`).
3. Нажмите **`Тест`** для проверки связи и задержки.
4. Переключите **`Qwen 4: Вкл`** и нажмите **`Сохранить` / `Применить`**.

**Способ Б — через `config.yaml`:**
```yaml
local_llm:
  enabled: true
  provider_name: Qwen 4 Local
  base_url: http://192.168.1.50:11434/v1
  model: qwen4
  vision_model: ''         # Опционально: qwen4-vl; если пусто — используется Gemini Vision
  connect_timeout_sec: 2.0 # Быстрый таймаут соединения
  health_ttl_sec: 15.0     # Кэш недоступности (0 мс задержки, пока ПК выключен)
  fallback_to_cloud: true  # Автоматический откат на Gemini/Groq
  disable_thinking: true   # Скрывает <think>...</think> из голосового ответа
```

> **Как работает авто-резерв:** если основной ПК выключен или вне сети, `LLMClient` кэширует статус недоступности на `health_ttl_sec` секунд и мгновенно маршрутизирует запросы в Gemini/Groq, не замедляя работу ноутбука.

---

## 5. Multi-Device Mesh (Ноутбук ↔ Основной ПК ↔ Телефон)

На каждом компьютере с Omarchy Linux клонируйте `jarvis-omarchy`, задайте уникальный `node.id` / `node.name` и общий `JARVIS_MESH_TOKEN` в `.env` (или используйте токен из `~/.config/jarvis-phonebox/token`).

### Пример `config.yaml` на ноутбуке:
```yaml
node:
  id: laptop
  name: Ноутбук
  role: hub
  port: 8777
  default_target: local
  sync_theme_to_peers: true
  sync_memory_to_peers: true
  peers:
    - id: pc
      name: Основной ПК
      url: http://192.168.1.50:8777
      token_env: JARVIS_PC_TOKEN   # опционально; иначе используется JARVIS_MESH_TOKEN
      aliases: [пк, комп, компьютер, десктоп, pc, desktop]
      capabilities: [qwen4, gpu, desktop_control]
      enabled: true
```

### Пример `config.yaml` на основном ПК:
```yaml
node:
  id: pc
  name: Основной ПК
  role: node
  port: 8777
  default_target: local
  sync_theme_to_peers: true
  sync_memory_to_peers: true
  peers:
    - id: laptop
      name: Ноутбук
      url: http://192.168.1.151:8777
      aliases: [ноут, ноутбук, laptop]
      capabilities: [desktop_control, voice]
      enabled: true
```

### Как отдавать команды между устройствами

1. **Естественной речью или текстом** (с телефона, ноутбука или ПК):
   - *«На компе открой Steam»*
   - *«На ПК проверь статус системы»*
   - *«На ноутбуке сделай скриншот»*
   - *«На всех устройствах поставь на паузу»*
   - *«Передай буфер обмена на ПК»*
   - *«Какие устройства сейчас подключены?»*
2. **Выбором целевого устройства в плашке `🖥 Узлы`** (в PhoneBox или Desktop HUD):
   - Все последующие текстовые и голосовые команды отправляются напрямую на выбранный узел (`Ноутбук`, `Основной ПК` или `Все устройства`).

### HTTP API Mesh (`:8777`, `Authorization: Bearer <token>`)

| Метод и путь | Назначение |
|---|---|
| `GET /health` | Проверка живости узла (без токена) |
| `GET /api/state` | Полное состояние HUD, темы, LLM, узлов, чата и подтверждений |
| `POST /api/theme` | Смена единого стиля (PhoneBox + HUD + Island + Mesh broadcast) |
| `POST /api/target` | Выбор целевого устройства (`local` / `<peer_id>` / `all`) |
| `POST /api/command` | Выполнение команды локально или на целевом узле |
| `POST /api/conversation/process` | Голосовой эндпоинт для Android-виджета микрофона PhoneBox |
| `GET /api/mesh/info` | Метаданные и живая телеметрия текущего узла |
| `GET /api/mesh/nodes` | Список всех узлов Mesh с онлайн-статусом (`?refresh=1`) |
| `POST /api/mesh/command` | Приём/пересылка команды от другого узла Mesh |
| `POST /api/mesh/theme` | Приём синхронизации темы от другого узла (`propagate: false`) |
| `POST /api/mesh/peers` | Добавление/обновление/удаление узлов Mesh |
| `GET/POST /api/mesh/clipboard` | Чтение и запись буфера обмена Wayland между устройствами |
| `POST /api/mesh/memory/sync` | Репликация заметок и фактов в SQLite между устройствами |
| `POST /api/llm/config` | Живое обновление настроек локального Qwen 4 API |
| `POST /api/llm/test` | Проверка доступности Qwen 4 API и списка моделей |

---

## 6. Быстрый откат изменений

Перед обновлением создан тег `rollback/pre-unified-stark` и резервная копия конфигов в `~/.config/jarvis-phonebox/backups/`.

```bash
cd ~/jarvis-omarchy
git checkout rollback/pre-unified-stark   # просмотр/откат кода
systemctl --user restart jarvis-phonebox.service
~/jarvis-omarchy/scripts/jarvis shutdown && ~/jarvis-omarchy/scripts/jarvis daemon-bg
```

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
   - Компактный нативный виджет микрофона Android **`jarvis-mic`** (`2×6`, `ha-voice`) слева слушает **напрямую с микрофона телефона** и отправляет распознанный текст на `POST /api/conversation/process` — полностью независимо от микрофона и чёлки ноутбука.
   - Панель **`jarvis-panel`** (`10×6`, `html`) отображает минималистичный Stark HUD, автоматически воспроизводит голосовой ответ (WAV) на телефоне и по нажатию на реактор повторяет/останавливает озвучку.
   - Домашний экран **`stark-home`** (`type: html`) отображает телеметрию ПК и синхронизируется с выбранной палитрой.
3. **Полная перекраска PhoneBox в реальном времени**:
   - Используются акцентные темы PhoneBox (`depth`, `amoled`, `midnight`, `slate`, `default` — без фиксированной зелёной темы `terminal`).
   - Обновляются `display.theme`, `display.accent`, `display.appearance` (`textColor`, `elementColor`, `controlColor`, `sliderColor`), все плитки `shortcuts` и экран `stark-home` через `PUT http://127.0.0.1:8765/api/settings`.
4. **Синхронизация истории**: `server.py` и `run_jarvis_desktop.py` используют общую базу SQLite FTS5 (`data/jarvis_memory.db`).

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

- При открытии отображается только **светящийся Arc Reactor**, статус, краткая строка последнего ответа и компактная панель плашек (без смайликов).
- **Чат скрыт по умолчанию** и не занимает экран.
- Нажатие на плашку **`ЧАТ`** (`Ctrl+L` на ПК) плавно раскрывает панель переписки, быстрые команды и поле ввода; повторное нажатие (или `Esc`) сворачивает её обратно.
- Если приходит новый ответ при закрытом чате, на плашке появляется индикатор (`•` / `[NEW]`).
- Баннер подтверждения опасных действий (`SafetyGate`) показывается поверх интерфейса автоматически, даже если чат свернут.

---

## 3. Единый стиль Stark на всех устройствах

Единый менеджер тем — [`jarvis/core/theme_manager.py`](../jarvis/core/theme_manager.py).

Доступны 6 пресетов Stark + произвольный HEX-цвет + 5 фонов (`hex`, `scan`, `radar`, `dots`, `clean`):

| Пресет | Название | Акцент | Фон | Оболочка PhoneBox |
|---|---|---|---|---|
| `mark7` | Mark VII | `#29d3ff` | Гекс-сетка | `depth` |
| `hulkbuster` | Hulkbuster | `#ffb547` | Сканлайны | `amoled` |
| `stealth` | Stealth | `#34d399` | Радар | `slate` |
| `violet` | Arc Violet | `#b47aff` | Точки | `depth` |
| `crimson` | Crimson | `#ff4d5e` | Радар | `amoled` |
| `frost` | Cryo Ice | `#8be9ff` | Чистый | `midnight` |

**Когда вы выбираете стиль в одном месте** (в PhoneBox по плашке `СТИЛЬ`, в Desktop HUD по плашке `СТИЛЬ` или в настройках PhoneBox):
1. Сохраняется атомарно в `~/.config/jarvis-phonebox/theme.json`.
2. Мгновенно перекрашивает **весь PhoneBox** (`display.theme`, `display.accent`, `display.appearance`, все плитки `shortcuts` и экран `stark-home` через `PUT http://127.0.0.1:8765/api/settings`).
3. Мгновенно обновляет **Desktop HUD** (палитру, реактор, фон `hex/scan/radar/dots/clean`, Status Pill).
4. Обновляет **Omarchy Dynamic Island** (`accent_hex` в `$XDG_RUNTIME_DIR/jarvis-island.json`).
5. Отправляет широковещательное обновление (`POST /api/mesh/theme`, `propagate=false`) на **все подключённые узлы ПК/ноутбука**.

---

## 4. Техническая подготовка под локальный Qwen 4 и любые другие AI API

Джарвис полностью готов к мгновенному запуску локального **Qwen 4** сразу после его установки:

- **Постоянный HTTP Keep-Alive пул** (`jarvis/core/llm.py`) — нулевые задержки на повторных TCP-рукопожатиях в LAN.
- **Автопоиск локального сервера в 1 клик** (`jarvis/core/local_llm_setup.py`, кнопка **`НАЙТИ QWEN`** в PhoneBox / **`НАЙТИ QWEN В СЕТИ`** в Desktop HUD) — автоматически сканирует `localhost` и все узлы Mesh на портах `11434` (Ollama), `8080` (`llama-server`), `8000` (vLLM) и `1234` (LM Studio), выбирает лучшую модель Qwen и Vision-модель.
- **Прогрев GPU VRAM** (кнопка **`ПРОГРЕТЬ VRAM`**, `POST /api/providers/warmup`) — держит веса модели в видеопамяти (`keep_alive: "30m"` для Ollama), чтобы первый голосовой ответ был мгновенным.
- **Максимальная скорость без «размышлений»** — автоматически передаёт `think: false` (Ollama) или `chat_template_kwargs: {"enable_thinking": false}` (vLLM/llama.cpp), а если конкретный сервер не поддерживает расширенные поля (HTTP 400/422), запоминает это и прозрачно повторяет стандартный OpenAI-запрос.
- **Надёжный вызов инструментов (Tool Calling)** — строгая нормализация ролей/полей для `llama.cpp`/vLLM + резервный парсер `<tool_call>{...}</tool_call>`, если локальная GGUF-модель отдаёт вызов инструмента в тексте.
- **Безотказный авто-резерв + авто-восстановление** — если ПК с Qwen 4 выключен, запросы мгновенно идут через **Gemini / Groq**. Как только ПК включается, фоновый Mesh heartbeat автоматически снимает cooldown и возвращает Qwen 4 в работу без перезапуска Джарвиса.

### Что и где писать (для пользователя и AI-агента)

| Поле | Что указывать | Пример |
|---|---|---|
| `name` | Понятное название нейросети | `Qwen 4 (Основной ПК)` или `DeepSeek` |
| `kind` | Протокол API | `openai_compatible` / `gemini` / `groq` |
| `base_url` | Адрес OpenAI-совместимого API (с `/v1` или без) | `http://192.168.1.50:11434/v1` или `https://api.deepseek.com/v1` |
| `model` | Имя модели на сервере | `qwen4`, `qwen2.5:32b`, `deepseek-chat` |
| `api_key` / `api_key_env` | Ключ (пусто для локального Qwen 4). При вводе в UI ключ сохраняется **только** в локальный `.env`, а в `config.yaml` пишется имя переменной `api_key_env`. | `AI_API_KEY_DEEPSEEK` |
| `priority` | Порядок выбора (`1` = главная, `20+` = резерв) | `1` для локального Qwen 4, `20` для Gemini |

### Способ А — в 1 команду на новом ПК с Omarchy Linux
```bash
git clone https://github.com/SAKEDA-hub/jarvis-omarchy.git ~/jarvis-omarchy
cd ~/jarvis-omarchy
./install_omarchy.sh
bash scripts/setup_qwen_pc.sh --expose-ollama
```
Затем на ноутбуке или в PhoneBox нажмите **`УЗЛЫ -> СКАНИРОВАТЬ`** (автопоиск по LAN UDP 8778) и **`ИИ / API -> НАЙТИ QWEN`**.

### Способ Б — через интерфейс PhoneBox или Desktop HUD
1. Откройте плашку **`ИИ / API`**.
2. Нажмите **`НАЙТИ QWEN`** (или выберите слот `qwen4_local` / **`+ Новый API-провайдер`** вручную).
3. Заполните `Название`, `Протокол`, `Адрес API (Base URL)`, `Имя модели` и (если нужно) `API-ключ`.
4. Нажмите **`ПРОВЕРИТЬ`** -> **`СОХРАНИТЬ API`** -> **`ПРОГРЕТЬ VRAM`**.

### Способ Б — напрямую в `config.yaml` + `.env`
```yaml
llm:
  active_provider_id: auto   # auto = по приоритету с авто-резервом, либо id конкретного провайдера
  providers:
    - id: qwen4_local
      name: Qwen 4 (Основной ПК)
      kind: openai_compatible
      base_url: http://192.168.1.50:11434/v1
      model: qwen4
      api_key_env: LOCAL_LLM_API_KEY
      enabled: true
      priority: 1
      disable_thinking: true
    - id: deepseek
      name: DeepSeek
      kind: openai_compatible
      base_url: https://api.deepseek.com/v1
      model: deepseek-chat
      api_key_env: AI_API_KEY_DEEPSEEK
      enabled: true
      priority: 10
      disable_thinking: true
```

> **Как работает авто-резерв:** если основной ПК с Qwen 4 выключен или недоступен, `LLMClient` кэширует статус на 15 секунд и мгновенно переводит запросы на следующий доступный провайдер (Gemini / Groq) без задержек.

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
   - *«Передай буфер обмена на ПК»* / *«Забери буфер обмена с ПК»*
   - *«Найди устройства и локальный Qwen в сети»*
   - *«Какие устройства сейчас подключены?»*
2. **Выбором целевого устройства в плашке `УЗЛЫ`** (в PhoneBox или Desktop HUD):
   - Кнопка **`СКАНИРОВАТЬ`** (`СКАН LAN`) находит другие Omarchy ПК по локальной сети (UDP `8778`, без передачи секретов) и подключает их в 1 нажатие.
   - Кнопки **`БУФЕР ->`** / **`БУФЕР <-`** мгновенно обмениваются буфером обмена Wayland.
   - При сохранении заметки (`remember_note`) она автоматически реплицируется на подключённые узлы (при `sync_memory_to_peers: true`).

### HTTP API Mesh и AI (`:8777`, `Authorization: Bearer <token>`)

| Метод и путь | Назначение |
|---|---|
| `GET /health` | Проверка живости узла (без токена) |
| `GET /api/state` | Полное состояние HUD, темы, LLM, узлов, чата и подтверждений |
| `POST /api/theme` | Смена единого стиля (PhoneBox + HUD + Island + Mesh broadcast) |
| `POST /api/target` | Выбор целевого устройства (`local` / `<peer_id>` / `all`) |
| `POST /api/command` | Выполнение команды локально или на целевом узле |
| `POST /api/conversation/process` | Голосовой эндпоинт для Android-виджета микрофона PhoneBox |
| `GET/POST /api/providers` | Список, добавление, активация, переключение и удаление любых AI API |
| `POST /api/providers/test` | Проверка доступности API и списка моделей |
| `POST /api/providers/autodiscover` | Автопоиск локальных серверов Qwen / Ollama / llama.cpp / vLLM / LM Studio |
| `POST /api/providers/warmup` | Прогрев локальной модели в GPU VRAM |
| `GET /api/mesh/info` | Метаданные и живая телеметрия текущего узла |
| `GET /api/mesh/pair-info` | Локальный LAN IP и адрес узла для быстрого сопряжения (без секретов) |
| `POST /api/mesh/discover` | UDP LAN автообнаружение других узлов J.A.R.V.I.S. (порт 8778) |
| `GET /api/mesh/nodes` | Список всех узлов Mesh с онлайн-статусом (`?refresh=1`) |
| `POST /api/mesh/command` | Приём/пересылка команды от другого узла Mesh |
| `POST /api/mesh/theme` | Приём синхронизации темы от другого узла (`propagate: false`) |
| `POST /api/mesh/peers` | Добавление/обновление/удаление узлов Mesh |
| `GET/POST /api/mesh/clipboard` | Чтение и запись буфера обмена Wayland |
| `POST /api/mesh/clipboard/sync` | Отправка (`push`) или получение (`pull`) буфера обмена с целевого узла |
| `POST /api/mesh/memory/sync` | Репликация заметок и фактов в SQLite между устройствами |

---

## 6. Быстрый откат изменений

Перед обновлением создан тег `rollback/pre-unified-stark` и резервная копия конфигов в `~/.config/jarvis-phonebox/backups/`.

```bash
cd ~/jarvis-omarchy
git checkout rollback/pre-unified-stark   # просмотр/откат кода
systemctl --user restart jarvis-phonebox.service
~/jarvis-omarchy/scripts/jarvis shutdown && ~/jarvis-omarchy/scripts/jarvis daemon-bg
```

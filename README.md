# J.A.R.V.I.S. для Omarchy Linux (Desktop HUD + Dynamic Island + PhoneBox + Qwen 4 Mesh)

Единая экосистема персонального AI-ассистента в стиле **Tony Stark / J.A.R.V.I.S.** для **Omarchy Linux (Arch Linux + Hyprland / Wayland)**, объединяющая **Desktop HUD**, **Omarchy Dynamic Island**, **PhoneBox**, локальный **Qwen 4 API** (с мгновенным облачным резервом Gemini/Groq) и **Multi-Device Mesh** между ноутбуком, основным ПК и смартфоном.

---

## Ключевые возможности

- **Минималистичная оболочка Stark HUD (Desktop + PhoneBox):**
  - При открытии виден только живой **Arc Reactor**, статус, краткая строка ответа и компактная панель плашек — без загромождения экрана.
  - **Чат закрыт по умолчанию** и плавно открывается по нажатию на плашку **`ЧАТ`** (`Ctrl+L` в Desktop HUD). Строгий футуристичный интерфейс без смайликов.
  - Адаптировано под экраны с дробным масштабированием (в т.ч. `1920×1200 @ 1.6x`) и смартфон в PhoneBox.
- **Единый стиль Stark для всех устройств (`jarvis/core/theme_manager.py`):**
  - 6 фирменных пресетов (**Mark VII**, **Hulkbuster**, **Stealth**, **Arc Violet**, **Crimson**, **Cryo Ice**), произвольный HEX-цвет и 5 фонов (`hex`, `scan`, `radar`, `dots`, `clean`).
  - Выбор стиля в одном месте (PhoneBox или Desktop HUD) **синхронно меняет оформление везде**: на всех экранах PhoneBox (включая Stark Home и все плитки), в Desktop HUD, в Omarchy Dynamic Island и на всех подключённых ПК по сети Mesh.
- **Локальный Qwen 4 + универсальный приём AI API (`jarvis/core/llm.py`, `local_llm_setup.py`):**
  - Потоковый Keep-Alive клиент для локального **Qwen 4** (Ollama, `llama-server`, vLLM, LM Studio) с автопоиском в сети, прогревом GPU VRAM, отключением «размышлений» (`think: false` с безопасным откатом), резервным парсером `<tool_call>` и поддержкой любых других OpenAI-совместимых API.
  - **Безотказный авто-резерв + самовосстановление**: без ПК работает **Gemini / Groq**, а как только ПК с Qwen 4 появляется в сети, фоновый heartbeat автоматически возвращает его в работу.
- **Multi-Device Mesh (Ноутбук ↔ Основной ПК ↔ Телефон):**
  - Быстрый Keep-Alive транспорт, UDP автообнаружение узлов в LAN (порт 8778), однокомандная настройка второго ПК (`scripts/setup_qwen_pc.sh`).
  - Отправляйте команды на любое устройство: *«На компе открой Steam»*, *«На ноутбуке сделай скриншот»*, *«На всех устройствах поставь на паузу»*, *«Передай/забери буфер обмена с ПК»* — или выбирайте цель в плашке **`УЗЛЫ`**.
  - Двусторонний буфер обмена Wayland, авто-репликация заметок в SQLite FTS5, живая телеметрия узлов и синхронизация темы.
- **Полный контроль над Omarchy Linux & Hyprland:**
  - Мгновенный T0-роутер (`~15 мс`), запуск приложений, управление Hyprland, PipeWire (`wpctl`), медиа (`playerctl`), браузером, Vision GUI-агент с физическим вводом (`/dev/uinput`) и защитой `SafetyGate`.
- **Голос и активация по слову «Джарвис»:**
  - Локальный `Silero ONNX VAD` + `faster-whisper` (без PyTorch), офлайн русский голос **Piper ONNX**, звуковой пакет Джарвиса из фильмов и опциональный **Telegram-мост**.

Подробная документация:
- **[docs/PHONEBOX_AND_MESH.md](docs/PHONEBOX_AND_MESH.md)** — руководство по PhoneBox, локальному Qwen 4 и Multi-Device Mesh.
- **[docs/AI_SYSTEM_BLUEPRINT.md](docs/AI_SYSTEM_BLUEPRINT.md)** — полный системный конфиг и чертёж всей экосистемы для AI-агента при настройке будущего ПК на Omarchy Linux.

---

## Структура репозитория

```text
jarvis-omarchy/
├── jarvis/
│   ├── core/
│   │   ├── engine.py         # Единый мозг (T0/T1/T2, wake-word, Mesh-роутинг, sound_pack)
│   │   ├── llm.py            # Потоковый Keep-Alive клиент: Qwen 4 / любые AI API -> Gemini / Groq резерв
│   │   ├── local_llm_setup.py # Автопоиск Ollama/llama.cpp/vLLM/LM Studio и прогрев GPU VRAM
│   │   ├── mesh.py           # Keep-Alive Mesh, UDP LAN discovery (8778), heartbeat и обмен буфером/заметками
│   │   ├── theme_manager.py  # Единый источник стилей Stark для всех устройств
│   │   ├── router.py         # Мгновенный T0-роутер команд
│   │   ├── memory.py         # Общая память SQLite + FTS5
│   │   ├── safety.py         # Подтверждение опасных действий (SafetyGate)
│   │   └── uinput_ctl.py     # Физическое управление мышью и клавиатурой (/dev/uinput)
│   ├── phonebox_bridge/
│   │   ├── server.py         # HTTP + Voice + Mesh сервер для PhoneBox (:8777)
│   │   ├── index.html        # Минималистичный Stark HUD со скрытым чатом и плашками
│   │   └── theme_sync.py     # Двусторонняя перекраска PhoneBox и экрана Stark Home
│   ├── ui/                   # Минималистичный Desktop HUD (Qt6), Arc Reactor, IPC Dynamic Island
│   ├── voice/                # Silero ONNX VAD + faster-whisper (STT), Piper/Edge (TTS), sound_pack
│   └── telegram_bridge/      # Опциональный Telegram-бот
├── tools/                    # Плагины (system_control, browser_agent, screen_agent, shell_tools, memory_tools, mesh_tools)
├── omarchy-dynamic-island/   # Вкладка J.A.R.V.I.S. для Omarchy Dynamic Island с живой темой
├── systemd/                  # Шаблон systemd-юнита jarvis-phonebox.service.example
├── docs/                     # Подробная документация по PhoneBox, Qwen 4 и Mesh
├── tests/                    # Автотесты единой темы, локального Qwen 4 и Mesh
├── scripts/                  # jarvis, jarvis-ctl, setup_qwen_pc.sh, download_piper_voice.py
├── config.yaml               # Конфигурация ассистента, Qwen 4, узлов Mesh, голоса и UI
├── .env.example              # Шаблон API-ключей и Mesh-токена (.env игнорируется git)
└── install_omarchy.sh        # Скрипт автоматической установки
```

---

## Быстрая установка на Omarchy Linux

```bash
git clone https://github.com/SAKEDA-hub/jarvis-omarchy.git ~/jarvis-omarchy
cd ~/jarvis-omarchy
chmod +x install_omarchy.sh
./install_omarchy.sh
```

### 1. Настройка `.env`

Откройте `.env` (файл защищён `chmod 600` и **никогда не попадает в Git**):

```bash
nvim ~/jarvis-omarchy/.env
```

```env
# Облачный LLM (работает сразу и как резерв, если ПК с Qwen 4 выключен):
GEMINI_API_KEY=ваш_ключ_gemini
GROQ_API_KEY=ваш_ключ_groq

# Локальный Qwen 4 на Omarchy PC (можно также включить прямо в интерфейсе HUD / PhoneBox):
LOCAL_LLM_ENABLED=false
LOCAL_LLM_BASE_URL=http://192.168.1.50:11434/v1
LOCAL_LLM_MODEL=qwen4

# Общий токен для синхронизации устройств в Jarvis Mesh:
JARVIS_MESH_TOKEN=
```

### 2. Запуск PhoneBox + Mesh Bridge (systemd)

```bash
mkdir -p ~/.config/systemd/user
cp ~/jarvis-omarchy/systemd/jarvis-phonebox.service.example ~/.config/systemd/user/jarvis-phonebox.service
systemctl --user daemon-reload
systemctl --user enable --now jarvis-phonebox.service
```

Подробнее о подключении виджетов PhoneBox, локального Qwen 4 и второго ПК смотрите в **[docs/PHONEBOX_AND_MESH.md](docs/PHONEBOX_AND_MESH.md)**.

### 3. Интеграция вкладки J.A.R.V.I.S. в Omarchy Dynamic Island

```bash
cp ~/jarvis-omarchy/omarchy-dynamic-island/pages/JarvisPage.qml \
   ~/.config/omarchy/plugins/io.github.ofa14-prog.dynamic-island/pages/
cp ~/jarvis-omarchy/omarchy-dynamic-island/components/JarvisReactor.qml \
   ~/.config/omarchy/plugins/io.github.ofa14-prog.dynamic-island/components/
cp ~/jarvis-omarchy/omarchy-dynamic-island/services/JarvisService.qml \
   ~/.config/omarchy/plugins/io.github.ofa14-prog.dynamic-island/services/
omarchy-shell shell rescanPlugins
```

### 4. Горячие клавиши и управление

| Действие | Хоткей / Команда |
|---|---|
| Открыть / скрыть Desktop HUD | `Super + Shift + J` или `~/jarvis-omarchy/scripts/jarvis toggle` |
| Открыть / скрыть плашку чата в HUD | `Ctrl + L` или плашка **`ЧАТ`** |
| Начать говорить сразу (PTT) | `Super + Alt + J` или кнопка **Говорить** в чёлке |
| Мгновенно остановить ответ / озвучку | `Super + Ctrl + J`, `Esc` в HUD или кнопка **Стоп** |
| Полностью выключить нейросеть | `Super + Ctrl + Shift + J` или кнопка **Выкл** |
| Прогнать автотесты | `.venv/bin/python tests/test_unified_system.py` |

---

## Безопасность

- Все ключи и токены хранятся исключительно локально (`.env`, `~/.config/jarvis-phonebox/token`) и исключены из Git.
- Все HTTP-эндпоинты PhoneBox и Mesh (кроме `/health`) защищены `Bearer`-авторизацией с `hmac.compare_digest`.
- Опасные команды (удаление файлов, `sudo`, `bash`, управление пакетами, питание ПК) защищены подтверждением через `SafetyGate`.

Полный список голосовых команд смотрите в [COMMANDS.md](COMMANDS.md).

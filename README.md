# J.A.R.V.I.S. для Omarchy Linux (Hyprland + Dynamic Island)

Лёгкий, быстрый и футуристичный голосовой AI-ассистент для **Omarchy Linux (Arch Linux + Hyprland / Wayland)** с голографическим **Desktop HUD** на Qt6 и нативной интеграцией в **Omarchy Dynamic Island** («чёлку»).

---

## Возможности

- **Футуристичный голографический интерфейс (Desktop HUD + Dynamic Island):**
  - Анимированный **Arc Reactor** (30 FPS, `0% CPU` в свёрнутом режиме) с вращающимися сегментными кольцами, орбитальными узлами, телеметрической шкалой и живой реакцией на голос.
  - Понятный русский интерфейс без загадочных значков, адаптированный под экраны с дробным масштабированием (в т.ч. `1920×1200 @ 1.6x`, `1200×714` логических пикселей).
  - Выделенная футуристичная вкладка **J.A.R.V.I.S.** внутри `io.github.ofa14-prog.dynamic-island` с живым статусом, реактором, кнопками управления и превью ответа.
- **Активация по слову «Джарвис»:**
  - Локальный `Silero ONNX VAD` + `faster-whisper` (CTranslate2, **без PyTorch**).
  - Нечёткое распознавание русских фонетических вариантов (`Джарвис`, `Джервис`, `Jarvis` и т.д.) + 12-секундное окно продолжения диалога.
  - Встроенная защита от эха динамиков, чтобы ассистент не перебивал сам себя.
- **Мгновенный «Стоп» и полное выключение нейросети:**
  - Кнопка **`Стоп`** (в Desktop HUD, в чёлке Dynamic Island, `Esc` или `Super + Ctrl + J`) мгновенно прерывает генерацию LLM, активную задачу и озвучку (`< 25 мс`).
  - Кнопка **`Выключить ИИ`** (в Desktop HUD, в чёлке, в трее и по `Super + Ctrl + Shift + J`) корректно останавливает все потоки нейросети и переводит Dynamic Island в статус `ВЫКЛ`.
- **Быстрое управление системой (~15–20 мс по прямому пути T0):**
  - Запуск нативных приложений и веб-приложений Omarchy (`Telegram`, `Chromium/Browser`, `Discord`, `YouTube`, `WhatsApp`, `ChatGPT`, `VS Code`, `Foot/Terminal`, `Nautilus`, `Obsidian`, `Steam` и др.) с очисткой лишних слов, поддержкой падежей и опечаток (`«Открой мне телеграмм»`, `«открой тлеграмм»`, `«Открой браузере»`).
  - Мгновенное открытие сайтов и поиск через системный браузер (`xdg-open`).
  - Управление воркспейсами Hyprland, громкостью PipeWire (`wpctl`), медиа (`playerctl`), скриншотами (`grim`), памятью SQLite FTS5 и Vision-анализом экрана.
  - Подтверждение человеком (голосом, в HUD или в чёлке) для опасных действий (`bash`, `sudo`, удаление файлов, управление пакетами, питание ПК).
- **Офлайн и облачная озвучка:**
  - Локальный русский голос **Piper ONNX** (`ru_RU-dmitri-medium`, ~60 МБ, без GPU) + опциональный **Edge-TTS**.
- **Опциональный Telegram-мост (24/7):**
  - Управление компьютером текстом и голосовыми сообщениями со смартфона через `aiogram`.

---

## Структура репозитория

```text
jarvis-omarchy/
├── jarvis/
│   ├── core/              # Движок, роутер T0/T1/T2, LLM-клиент (Gemini / Groq), память SQLite FTS5, SafetyGate
│   ├── voice/             # Потоковый Silero ONNX VAD + faster-whisper (STT), Piper/Edge (TTS), голосовой пайплайн
│   ├── ui/                # Голографический Desktop HUD (Qt6), Arc Reactor Orb, IPC-мост для Dynamic Island
│   └── telegram_bridge/   # Опциональный Telegram-бот
├── tools/                 # Плагины инструментов (system_control, browser_agent, screen_agent, shell_tools, memory_tools)
├── scripts/
│   ├── jarvis             # Лаунчер (hud | daemon-bg | toggle | stop | shutdown) с single-instance и systemd scope
│   ├── jarvis-ctl         # Быстрый IPC-клиент для Dynamic Island и горячих клавиш Hyprland
│   └── download_piper_voice.py
├── omarchy-dynamic-island/# Исходники вкладки J.A.R.V.I.S. для Omarchy Dynamic Island
│   ├── pages/JarvisPage.qml
│   ├── components/JarvisReactor.qml
│   └── services/JarvisService.qml
├── config.yaml            # Конфигурация ассистента, голоса, моделей и интерфейса
├── .env.example           # Шаблон для API-ключей (реальный .env игнорируется git)
├── install_omarchy.sh     # Скрипт автоматической установки
└── COMMANDS.md            # Справочник команд и инструкция по добавлению своих инструментов
```

---

## Быстрая установка на Omarchy Linux

```bash
git clone https://github.com/SAKEDA-hub/jarvis-omarchy.git ~/jarvis-omarchy
cd ~/jarvis-omarchy
chmod +x install_omarchy.sh
./install_omarchy.sh
```

### 1. Настройка API-ключей

Откройте `.env` (файл защищён `chmod 600` и **никогда не попадает в Git**):

```bash
nvim ~/jarvis-omarchy/.env
```

Заполните минимум один LLM-ключ:

```env
GEMINI_API_KEY=ваш_ключ_gemini
# Опционально (для сверхбыстрого Tier 1 < 0.5 с):
GROQ_API_KEY=ваш_ключ_groq
# Опционально (управление с телефона):
TELEGRAM_BOT_TOKEN=
TELEGRAM_USER_ID=
```

### 2. Интеграция вкладки J.A.R.V.I.S. в Omarchy Dynamic Island

Если у вас установлен плагин `io.github.ofa14-prog.dynamic-island`, скопируйте файлы вкладки Джарвиса:

```bash
cp ~/jarvis-omarchy/omarchy-dynamic-island/pages/JarvisPage.qml \
   ~/.config/omarchy/plugins/io.github.ofa14-prog.dynamic-island/pages/
cp ~/jarvis-omarchy/omarchy-dynamic-island/components/JarvisReactor.qml \
   ~/.config/omarchy/plugins/io.github.ofa14-prog.dynamic-island/components/
cp ~/jarvis-omarchy/omarchy-dynamic-island/services/JarvisService.qml \
   ~/.config/omarchy/plugins/io.github.ofa14-prog.dynamic-island/services/
omarchy-shell shell rescanPlugins
```

### 3. Интеграция с Hyprland (Omarchy Lua)

**Автозапуск в фоне** (`~/.config/hypr/autostart.lua`):
```lua
o.launch_on_start("/home/$USER/jarvis-omarchy/scripts/jarvis daemon-bg")
```

**Глобальные горячие клавиши** (`~/.config/hypr/bindings.lua`):
```lua
o.bind("SUPER + ALT + J", "J.A.R.V.I.S. Voice", "/home/$USER/jarvis-omarchy/scripts/jarvis-ctl ptt")
o.bind("SUPER + SHIFT + J", "J.A.R.V.I.S. HUD", "/home/$USER/jarvis-omarchy/scripts/jarvis toggle")
o.bind("SUPER + CTRL + J", "J.A.R.V.I.S. Stop", "/home/$USER/jarvis-omarchy/scripts/jarvis-ctl stop")
o.bind("SUPER + CTRL + SHIFT + J", "J.A.R.V.I.S. Shutdown", "/home/$USER/jarvis-omarchy/scripts/jarvis-ctl shutdown")
```

**Плавающее центрированное окно HUD** (`~/.config/hypr/hyprland.lua`):
```lua
o.window({ class = "^jarvis$" }, {
  float = true,
  center = true,
  size = { 1020, 620 },
  border_size = 0,
})
```

После редактирования проверьте конфиг:
```bash
hyprctl reload && hyprctl configerrors
```

---

## Управление и горячие клавиши

| Действие | Хоткей / Команда |
|---|---|
| Открыть / скрыть Desktop HUD | `Super + Shift + J` или `~/jarvis-omarchy/scripts/jarvis toggle` |
| Начать говорить сразу (без слова «Джарвис») | `Super + Alt + J` или кнопка **Говорить** в чёлке |
| Мгновенно остановить ответ / озвучку | `Super + Ctrl + J`, `Esc` в HUD или кнопка **Стоп** |
| Полностью выключить всю нейросеть | `Super + Ctrl + Shift + J` или кнопка **Выключить ИИ** |
| Переключить активацию по слову «Джарвис» | Кнопка **«Джарвис»: Вкл/Выкл** в HUD или чёлке |
| Полноэкранный режим HUD | `F11` или кнопка **Весь экран** |

---

## Архитектура IPC (Desktop HUD ↔ Dynamic Island)

- Приложение работает в **одном процессе** (без дублирования ОЗУ и микрофона).
- Состояние публикуется атомарно в `$XDG_RUNTIME_DIR/jarvis-island.json`.
- Управление из Dynamic Island и хоткеев Hyprland идёт через Unix Domain Socket `$XDG_RUNTIME_DIR/jarvis.ipc` (`scripts/jarvis-ctl`).

---

## Безопасность

- Все секреты хранятся исключительно в локальном `.env` (исключён из Git).
- Опасные команды (удаление файлов, `sudo`, `bash`, управление пакетами, перезагрузка/выключение ПК) защищены подтверждением через `SafetyGate`.

Полный список голосовых команд и руководство по добавлению собственных инструментов смотрите в [COMMANDS.md](COMMANDS.md).

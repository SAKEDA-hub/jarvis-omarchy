"""End-to-end verification tests for unified Stark Theme, Local Qwen 4 API, Mesh & PhoneBox bridge."""

from __future__ import annotations

import asyncio
import json
import sys
import tempfile
from pathlib import Path

from aiohttp import web

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from jarvis.config import AIProviderConfig, LocalLLMConfig, NodeMeshConfig, PeerNodeConfig, Settings, load_settings, save_settings, upsert_env_secret
from jarvis.core.engine import JarvisCore, _looks_like_phantom_action
from jarvis.core.llm import LLMClient, StreamEvent
from jarvis.core.local_llm_setup import pick_best_models, probe_openai_server, warmup_local_model
from jarvis.core.mesh import MeshDiscoveryResponder, MeshManager
from jarvis.core.router import CommandRouter
from jarvis.core.theme_manager import PRESETS, build_theme, derive_palette, resolve_preset_key
from jarvis.core.workflows import WorkflowStore, bind_workflow_steps
from tools.screen_agent import compute_patch_diff, compute_zoom_crop_rect, translate_crop_point


def test_theme_manager() -> None:
    assert resolve_preset_key("cyan") == "mark7"
    assert resolve_preset_key("gold") == "hulkbuster"
    assert resolve_preset_key("emerald") == "stealth"
    assert resolve_preset_key("ice") == "frost"

    for key, pr in PRESETS.items():
        th = build_theme({"preset": key})
        assert th["preset"] == key
        assert th["accent"] == pr["accent"].lower()
        assert th["env"] == pr["env"]
        assert th["bg"].startswith("#") and len(th["bg"]) == 7

    custom = build_theme({"preset": "custom", "accent": "#ff8800", "env": "radar"})
    assert custom["accent"] == "#ff8800"
    assert custom["env"] == "radar"
    pal = derive_palette("#ff8800")
    assert all(pal[k].startswith("#") for k in ("bg", "card_bg", "ice", "muted"))
    print("✓ theme_manager passed")


def test_config_no_secrets_saved() -> None:
    with tempfile.TemporaryDirectory() as td:
        cfg_path = Path(td) / "config.yaml"
        env_path = Path(td) / ".env"
        env_var = upsert_env_secret("AI_API_KEY_DEEPSEEK", "sk-deepseek-test-99999", env_path=env_path)
        assert env_var == "AI_API_KEY_DEEPSEEK"
        assert "sk-deepseek-test-99999" in env_path.read_text(encoding="utf-8")

        s = Settings(
            gemini_api_key="AIzaFakeSecretKey12345",
            groq_api_key="gsk_FakeSecretKey12345",
            local_llm_api_key="sk-local-secret-12345",
            mesh_token="mesh-secret-token-12345",
        )
        s.llm.providers = [
            AIProviderConfig(
                id="deepseek",
                name="DeepSeek",
                kind="openai_compatible",
                base_url="https://api.deepseek.com/v1",
                model="deepseek-chat",
                api_key_env=env_var,
                priority=5,
            )
        ]
        save_settings(s, cfg_path)
        raw = cfg_path.read_text(encoding="utf-8")
        assert "AIzaFakeSecretKey12345" not in raw
        assert "gsk_FakeSecretKey12345" not in raw
        assert "sk-local-secret-12345" not in raw
        assert "mesh-secret-token-12345" not in raw
        assert "sk-deepseek-test-99999" not in raw
        loaded = load_settings(cfg_path, env_path=env_path)
        assert loaded.ui.chat_open_by_default is False
        assert loaded.local_llm.fallback_to_cloud is True
        ids = [p.id for p in loaded.effective_providers()]
        assert "qwen4_local" in ids and "deepseek" in ids and "gemini_cloud" in ids
    print("✓ config_no_secrets_saved passed")


async def test_local_qwen_streaming_and_tool_calls() -> None:
    async def handle_models(_req: web.Request) -> web.Response:
        return web.json_response({"data": [{"id": "qwen4-32b"}, {"id": "qwen4-vl"}]})

    async def handle_chat(req: web.Request) -> web.StreamResponse:
        body = await req.json()
        resp = web.StreamResponse(status=200, headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)

        if body.get("tools"):
            chunks = [
                {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "call_1", "function": {"name": "system_status", "arguments": "{}"}}]}}]},
            ]
        else:
            chunks = [
                {"choices": [{"delta": {"content": "<think>скрытые рассуждения</think>Системы "}}]},
                {"choices": [{"delta": {"content": "в норме, сэр."}}]},
            ]
        for ch in chunks:
            await resp.write(f"data: {json.dumps(ch, ensure_ascii=False)}\n\n".encode("utf-8"))
        await resp.write(b"data: [DONE]\n\n")
        await resp.write_eof()
        return resp

    app = web.Application()
    app.router.add_get("/v1/models", handle_models)
    app.router.add_post("/v1/chat/completions", handle_chat)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    try:
        s = Settings(
            local_llm=LocalLLMConfig(
                enabled=True,
                base_url=f"http://127.0.0.1:{port}/v1",
                model="qwen4-32b",
                fallback_to_cloud=True,
                disable_thinking=True,
            )
        )
        llm = LLMClient(s)

        ok, ms, detail, models = await llm.ping_local_llm()
        assert ok and "qwen4-32b" in models and ms >= 0

        # 1. Text streaming with <think> stripped
        text_parts: list[str] = []
        async for ev in llm.stream_turn(
            tier="T1_FAST",
            system_prompt="You are Jarvis",
            messages=[{"role": "user", "content": "Привет"}],
            tools=None,
        ):
            if ev.kind == "text":
                text_parts.append(ev.text)
        joined = "".join(text_parts)
        assert "скрытые" not in joined
        assert joined == "Системы в норме, сэр.", f"Unexpected text: {joined!r}"

        # 2. Tool call streaming
        calls = []
        async for ev in llm.stream_turn(
            tier="T1_FAST",
            system_prompt="You are Jarvis",
            messages=[{"role": "user", "content": "Статус"}],
            tools=[{"type": "function", "function": {"name": "system_status", "description": "status", "parameters": {"type": "object", "properties": {}}}}],
        ):
            if ev.kind == "tool_calls":
                calls.extend(ev.tool_calls)
        assert len(calls) == 1 and calls[0].name == "system_status"
        assert llm.get_status()["mode"] == "local"
    finally:
        await runner.cleanup()

    # 3. Unreachable local Qwen sets cooldown without hanging
    s_down = Settings(
        local_llm=LocalLLMConfig(
            enabled=True,
            base_url="http://127.0.0.1:1/v1",
            model="qwen4",
            connect_timeout_sec=0.5,
            health_ttl_sec=15.0,
            fallback_to_cloud=True,
        )
    )
    llm_down = LLMClient(s_down)
    ok_d, _, _, _ = await llm_down.ping_local_llm()
    assert not ok_d
    assert llm_down.get_status()["local_cooldown"] is True
    assert llm_down.get_status()["mode"] == "fallback"
    print("✓ local_qwen_streaming_and_tool_calls passed")


async def test_mesh_routing_and_theme_broadcast() -> None:
    received_themes: list[dict] = []
    received_cmds: list[str] = []

    async def handle_info(req: web.Request) -> web.Response:
        assert req.headers.get("Authorization") == "Bearer test-mesh-token"
        return web.json_response(
            {
                "id": "pc",
                "name": "Основной ПК",
                "role": "node",
                "hostname": "omarchy-pc",
                "telemetry": {"cpu_pct": 12.0, "ram_used_gb": 8.0, "ram_total_gb": 64.0},
                "llm": {"mode": "local", "badge": "Qwen 4 Local"},
            }
        )

    async def handle_cmd(req: web.Request) -> web.Response:
        body = await req.json()
        received_cmds.append(body["text"])
        return web.json_response({"ok": True, "reply": "Запускаю Steam на ПК, сэр.", "tier": "T0_INSTANT", "tools": ["open_application"]})

    async def handle_theme(req: web.Request) -> web.Response:
        body = await req.json()
        assert body.get("propagate") is False
        received_themes.append(body["theme"])
        return web.json_response({"ok": True})

    app = web.Application()
    app.router.add_get("/api/mesh/info", handle_info)
    app.router.add_post("/api/mesh/command", handle_cmd)
    app.router.add_post("/api/mesh/theme", handle_theme)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    try:
        # 1. With NO peers configured, "на компе открой стим" stays local (does not break!)
        s_solo = Settings()
        solo_mesh = MeshManager(s_solo)
        assert solo_mesh.extract_target_device("на компе открой стим") == (None, "на компе открой стим")

        # 2. With PC peer configured, natural-language routing & dispatch work
        s_mesh = Settings(
            mesh_token="test-mesh-token",
            node=NodeMeshConfig(
                id="laptop",
                name="Ноутбук",
                peers=[
                    PeerNodeConfig(
                        id="pc",
                        name="Основной ПК",
                        url=f"http://127.0.0.1:{port}",
                        aliases=["пк", "комп", "компьютер", "pc"],
                    )
                ],
            ),
        )
        mesh = MeshManager(s_mesh)
        assert mesh.extract_target_device("на компе открой стим") == ("pc", "открой стим")
        assert mesh.extract_target_device("на ноутбуке сделай скриншот") == ("local", "сделай скриншот")
        assert mesh.extract_target_device("на всех устройствах поставь на паузу") == ("all", "поставь на паузу")

        nodes = await mesh.list_nodes(force_refresh=True)
        assert len(nodes) == 2
        assert nodes[1]["id"] == "pc" and nodes[1]["online"] is True

        res = await mesh.dispatch_command("комп", "открой стим", source="phonebox")
        assert res["ok"] is True and "Steam" in res["reply"]
        assert received_cmds == ["открой стим"]

        synced = await mesh.broadcast_theme(build_theme({"preset": "hulkbuster"}))
        assert synced == ["pc"]
        assert len(received_themes) == 1 and received_themes[0]["preset"] == "hulkbuster"
        await mesh.close()
    finally:
        await runner.cleanup()
    print("✓ mesh_routing_and_theme_broadcast passed")


async def test_local_qwen_inline_tool_calls_and_400_retry() -> None:
    seen_payloads: list[dict] = []

    async def handle_chat(req: web.Request) -> web.StreamResponse:
        body = await req.json()
        seen_payloads.append(body)
        # Reject non-standard Qwen kwargs to verify automatic HTTP 400 fallback + memoization
        if "chat_template_kwargs" in body or "think" in body or "keep_alive" in body:
            return web.json_response({"error": "unsupported extra field"}, status=400)

        resp = web.StreamResponse(status=200, headers={"Content-Type": "text/event-stream"})
        await resp.prepare(req)
        chunks = [
            {
                "choices": [
                    {
                        "delta": {
                            "content": '<tool_call>{"name": "open_application", "arguments": {"app_name": "steam"}}</tool_call>'
                        }
                    }
                ]
            }
        ]
        for ch in chunks:
            await resp.write(f"data: {json.dumps(ch, ensure_ascii=False)}\n\n".encode("utf-8"))
        await resp.write(b"data: [DONE]\n\n")
        await resp.write_eof()
        return resp

    app = web.Application()
    app.router.add_post("/v1/chat/completions", handle_chat)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    try:
        s = Settings(
            local_llm=LocalLLMConfig(
                enabled=True,
                base_url=f"http://127.0.0.1:{port}/v1",
                model="qwen4-local",
                disable_thinking=True,
            )
        )
        llm = LLMClient(s)
        calls = []
        async for ev in llm.stream_turn(
            tier="T1_FAST",
            system_prompt="You are Jarvis",
            messages=[{"role": "user", "content": "Открой стим"}],
            tools=[
                {
                    "type": "function",
                    "function": {
                        "name": "open_application",
                        "description": "open app",
                        "parameters": {"type": "object", "properties": {"app_name": {"type": "string"}}},
                    },
                }
            ],
        ):
            if ev.kind == "tool_calls":
                calls.extend(ev.tool_calls)
        assert len(calls) == 1
        assert calls[0].name == "open_application"
        assert calls[0].arguments == {"app_name": "steam"}
        # First request had chat_template_kwargs -> 400 -> retried cleanly without it
        assert len(seen_payloads) == 2
        assert "chat_template_kwargs" in seen_payloads[0]
        assert "chat_template_kwargs" not in seen_payloads[1]
        await llm.close()
    finally:
        await runner.cleanup()
    print("✓ local_qwen_inline_tool_calls_and_400_retry passed")


async def test_local_llm_autodiscover_and_warmup() -> None:
    best_chat, best_vis = pick_best_models(["llama3:8b", "qwen4:32b", "qwen2.5-vl:7b"])
    assert best_chat == "qwen4:32b"
    assert best_vis == "qwen2.5-vl:7b"

    async def handle_models(_req: web.Request) -> web.Response:
        return web.json_response({"data": [{"id": "qwen4:32b"}, {"id": "qwen4-vl:7b"}]})

    async def handle_chat(_req: web.Request) -> web.Response:
        return web.json_response({"choices": [{"message": {"role": "assistant", "content": "OK"}}]})

    app = web.Application()
    app.router.add_get("/v1/models", handle_models)
    app.router.add_post("/v1/chat/completions", handle_chat)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    try:
        found = await probe_openai_server("127.0.0.1", port, "/v1", "Ollama")
        assert found is not None
        assert found["recommended_model"] == "qwen4:32b"
        assert found["recommended_vision_model"] == "qwen4-vl:7b"

        ok, ms, detail = await warmup_local_model(found["base_url"], "qwen4:32b")
        assert ok is True and ms >= 0 and "qwen4:32b" in detail
    finally:
        await runner.cleanup()
    print("✓ local_llm_autodiscover_and_warmup passed")


async def test_mesh_clipboard_heartbeat_and_udp_discovery() -> None:
    remote_clipboard = {"text": "Текст с основного ПК"}
    synced_themes: list[dict] = []

    async def handle_info(_req: web.Request) -> web.Response:
        return web.json_response({"id": "pc", "name": "Основной ПК", "role": "node", "telemetry": {"cpu_pct": 9.0}})

    async def handle_cb_get(_req: web.Request) -> web.Response:
        return web.json_response({"ok": True, "text": remote_clipboard["text"]})

    async def handle_cb_post(req: web.Request) -> web.Response:
        body = await req.json()
        remote_clipboard["text"] = body["text"]
        return web.json_response({"ok": True})

    async def handle_theme(req: web.Request) -> web.Response:
        body = await req.json()
        synced_themes.append(body["theme"])
        return web.json_response({"ok": True})

    app = web.Application()
    app.router.add_get("/api/mesh/info", handle_info)
    app.router.add_get("/api/mesh/clipboard", handle_cb_get)
    app.router.add_post("/api/mesh/clipboard", handle_cb_post)
    app.router.add_post("/api/mesh/theme", handle_theme)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]

    responder = MeshDiscoveryResponder(
        Settings(
            node=NodeMeshConfig(id="pc", name="Основной ПК", role="node", port=port),
            local_llm=LocalLLMConfig(enabled=True, base_url="http://127.0.0.1:11434/v1", model="qwen4"),
        ),
        port=18778,
    )
    started = await responder.start()
    assert started is True

    try:
        s = Settings(
            mesh_token="mesh-secret-never-broadcast",
            local_llm=LocalLLMConfig(enabled=True, base_url="http://127.0.0.1:1/v1", model="qwen4"),
            node=NodeMeshConfig(
                id="laptop",
                name="Ноутбук",
                peers=[PeerNodeConfig(id="pc", name="Основной ПК", url=f"http://127.0.0.1:{port}", aliases=["пк", "комп"])],
            ),
        )
        mesh = MeshManager(s)
        llm = LLMClient(s)

        # Put local provider in cooldown, then run heartbeat -> coming online clears cooldown & syncs theme!
        llm._mark_failure("qwen4_local", "simulated offline")
        assert llm._in_cooldown("qwen4_local") is True
        hb = await mesh.heartbeat_tick(llm_client=llm, theme=build_theme({"preset": "stealth"}))
        assert hb["came_online"] == ["pc"]
        assert llm._in_cooldown("qwen4_local") is False
        assert len(synced_themes) == 1 and synced_themes[0]["preset"] == "stealth"

        # Clipboard pull & push
        pulled = await mesh.pull_clipboard("pc", write_local=False)
        assert pulled["ok"] is True and pulled["text"] == "Текст с основного ПК"
        pushed = await mesh.push_clipboard("pc", "Новые данные с ноутбука")
        assert pushed["ok"] is True and remote_clipboard["text"] == "Новые данные с ноутбука"

        # UDP LAN discovery (non-secret!)
        discovered = await mesh.discover_lan_nodes(
            timeout_sec=0.5, port=18778, target_hosts=["127.0.0.1"], include_self=True
        )
        assert len(discovered) == 1
        assert discovered[0]["id"] == "pc"
        assert discovered[0]["has_local_llm"] is True
        assert "mesh-secret-never-broadcast" not in json.dumps(discovered)
        assert "token" not in discovered[0]

        pair_info = mesh.get_pairing_info()
        assert "url" in pair_info and "mesh-secret-never-broadcast" not in json.dumps(pair_info)

        await mesh.close()
        await llm.close()
    finally:
        responder.stop()
        await runner.cleanup()
    print("✓ mesh_clipboard_heartbeat_and_udp_discovery passed")


def test_opensky_zoom_shortcuts_and_workflows() -> None:
    from PIL import Image, ImageDraw

    # 1. Close-up zoom geometry & coordinate translation
    px_box, region = compute_zoom_crop_rect(1920, 1200, 500.0, 400.0, span_w=280.0, span_h=220.0)
    assert px_box[2] > px_box[0] and px_box[3] > px_box[1]
    fx, fy = translate_crop_point(500.0, 500.0, region)
    assert abs(fx - 500.0) < 2.0 and abs(fy - 400.0) < 2.0

    # 2. Post-click pixel diff verification
    im_a = Image.new("RGB", (400, 300), (10, 20, 30))
    im_b = im_a.copy()
    assert compute_patch_diff(im_a, im_b, 500.0, 500.0) == 0.0
    draw = ImageDraw.Draw(im_b)
    draw.rectangle([180, 130, 220, 170], fill=(240, 240, 240))
    assert compute_patch_diff(im_a, im_b, 500.0, 500.0) > 20.0

    # 3. Fast local shortcuts + 15s directional scroll memory + diagnostics + workflow T0 routing
    router = CommandRouter()
    assert router.route("следующая вкладка").fast_args == {"keys": "ctrl+tab"}
    assert router.route("верни закрытую вкладку").fast_args == {"keys": "ctrl+shift+t"}
    assert router.route("вкладка 3").fast_args == {"keys": "ctrl+3"}
    assert router.route("увеличь масштаб").fast_args == {"keys": "ctrl+equal"}
    assert router.route("найди на странице").fast_args == {"keys": "ctrl+f"}
    assert router.route("проверь компьютер").fast_tool == "diagnose_computer"
    assert router.route("список сценариев").fast_tool == "list_workflows"
    r_wf = router.route("запусти сценарий поиск с linux kernel")
    assert r_wf.fast_tool == "run_workflow" and r_wf.fast_args == {"name": "поиск", "value": "linux kernel"}

    r_sc = router.route("прокрути вниз чуть-чуть")
    assert r_sc.fast_args == {"action": "scroll", "scroll_amount": -2}
    r_more = router.route("ещё чуть-чуть")
    assert r_more.fast_tool == "mouse_action" and r_more.fast_args == {"action": "scroll", "scroll_amount": -2}

    # 4. Parameterized WorkflowStore (atomic JSON 0o600 + safe literal binding)
    with tempfile.TemporaryDirectory() as td:
        store = WorkflowStore(Path(td) / "workflows.json")
        saved = store.save_workflow(
            "Поиск на странице",
            ["найди на странице", "wait 200", "напечатай {{query}} и нажми энтер"],
        )
        assert saved["name"] == "поиск-на-странице"
        assert saved["fields"] == ["query"]
        bound = bind_workflow_steps(saved["steps"], saved["fields"], single_value="qwen 4\nomarchy")
        assert bound[2] == "напечатай qwen 4 omarchy и нажми энтер"
        assert len(store.list_workflows()) == 1
        assert store.delete_workflow("поиск-на-странице") is True
        assert store.list_workflows() == []
    print("✓ opensky_zoom_shortcuts_and_workflows passed")


async def test_phantom_action_guard_and_multistep_routing() -> None:
    router = CommandRouter()

    # 1. Concrete "зайди в браузер и пропиши <query>" runs browser_search directly
    d1 = router.route("зайди в браузер и пропиши погода в Москве")
    assert d1.tier == "T0_INSTANT" and d1.fast_tool == "browser_search"
    assert d1.fast_args["query"] == "погода в москве"

    # 2. Vague "зайди в браузер и пропиши что-то там" goes to T2_SMART (never stops at open_application!)
    d2 = router.route("зайди в браузер и пропиши что-то там")
    assert d2.tier == "T2_SMART"

    # 3. Multi-step "открой телеграм и напиши маме привет" goes to T2_SMART (never hijacked by T0 open_application!)
    d3 = router.route("открой телеграм и напиши маме привет")
    assert d3.tier == "T2_SMART"

    # 4. Phantom action detector catches fake promises and allows clarifying questions
    assert _looks_like_phantom_action("открой браузер и найди котиков", "Принято, перехожу к выполнению.") is True
    assert _looks_like_phantom_action("зайди в браузер и пропиши что-то там", "Что именно мне ввести в браузере, сэр?") is False

    # 5. End-to-end JarvisCore test: model first promises action without tool -> Guard retries -> model asks clarifying question!
    with tempfile.TemporaryDirectory() as td:
        s = Settings()
        s.memory.db_path = str(Path(td) / "mem.db")
        core = JarvisCore(s)
        await core.init()

        turns = 0

        async def _fake_stream_turn(**_kwargs):
            nonlocal turns
            turns += 1
            if turns == 1:
                yield StreamEvent(kind="text", text="Принято, сэр, перехожу к выполнению.")
                yield StreamEvent(kind="done")
            else:
                yield StreamEvent(kind="text", text="Что именно мне ввести в браузере, сэр?")
                yield StreamEvent(kind="done")

        core.llm.stream_turn = _fake_stream_turn  # type: ignore[assignment]
        resp = await core.handle_input("зайди в браузер и пропиши что-то там", source="pc_text")
        assert turns == 2, f"Expected Phantom Action Guard retry, got {turns} turns"
        assert "Что именно" in resp.text
        assert resp.expects_followup is True
        await core.shutdown()
    print("✓ phantom_action_guard_and_multistep_routing passed")


async def main() -> None:
    test_theme_manager()
    test_config_no_secrets_saved()
    test_opensky_zoom_shortcuts_and_workflows()
    await test_phantom_action_guard_and_multistep_routing()
    await test_local_qwen_streaming_and_tool_calls()
    await test_local_qwen_inline_tool_calls_and_400_retry()
    await test_local_llm_autodiscover_and_warmup()
    await test_mesh_routing_and_theme_broadcast()
    await test_mesh_clipboard_heartbeat_and_udp_discovery()
    print("\nALL UNIFIED SYSTEM TESTS PASSED!")


if __name__ == "__main__":
    asyncio.run(main())

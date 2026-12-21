"""J.A.R.V.I.S. Multi-Device Mesh Coordinator (Laptop <-> Desktop PC <-> PhoneBox).

Enables seamless cross-device command execution, theme synchronization,
clipboard transfer, note replication, and live node telemetry across all
Omarchy Linux machines running J.A.R.V.I.S.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import socket
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx
import psutil

from jarvis.config import PeerNodeConfig, Settings, save_settings
from jarvis.core.local_llm_setup import get_lan_ip

log = logging.getLogger("jarvis.mesh")

TOKEN_FILE = Path.home() / ".config" / "jarvis-phonebox" / "token"
MESH_DISCOVERY_PORT = 8778

_ALL_TARGETS = {"all", "все", "везде", "всех", "всех устройствах", "обоих"}
_LOCAL_TARGETS = {"local", "this", "self", "здесь", "тут", "локально", "этот"}

# Matches "на компе открой стим", "на пк проверь статус", "пк: открой браузер"
_PREFIX_TARGET_RE = re.compile(
    r"^(?:(?:выполни|сделай|запусти|скажи|передай)\s+)?(?:на\s+)?([a-zа-яё0-9_-]{2,20})(?:\s+(?:пк|компьютере|ноутбуке))?\s*[:,—-]?\s+(.+)$",
    re.IGNORECASE,
)


def _normalize_peer_url(url: str) -> str:
    u = url.strip().rstrip("/")
    if not u:
        return ""
    if not u.startswith(("http://", "https://")):
        u = "http://" + u
    return u


def _default_local_token() -> str:
    try:
        if TOKEN_FILE.exists():
            return TOKEN_FILE.read_text(encoding="utf-8").strip()
    except Exception:
        pass
    return ""


def _collect_local_telemetry() -> dict[str, Any]:
    try:
        cpu = round(float(psutil.cpu_percent(interval=None)), 1)
        vm = psutil.virtual_memory()
        batt = psutil.sensors_battery()
        return {
            "cpu_pct": cpu,
            "ram_pct": round(vm.percent, 1),
            "ram_used_gb": round(vm.used / (1024**3), 1),
            "ram_total_gb": round(vm.total / (1024**3), 1),
            "battery_pct": round(batt.percent) if batt is not None else None,
            "uptime_sec": int(max(0.0, time.time() - psutil.boot_time())),
        }
    except Exception:
        return {}


class MeshManager:
    """Async multi-device mesh client for routing commands, themes, clipboard & memory across nodes."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._peer_cache: dict[str, dict[str, Any]] = {}
        self._peer_cache_ts: float = 0.0
        self._cache_ttl: float = 8.0
        self._peer_online_state: dict[str, bool] = {}
        self._http_pool: httpx.AsyncClient | None = None

    def _get_http_pool(self) -> httpx.AsyncClient:
        """Return a persistent HTTP Keep-Alive pool for low-latency LAN Mesh calls."""
        if self._http_pool is None or self._http_pool.is_closed:
            self._http_pool = httpx.AsyncClient(
                limits=httpx.Limits(
                    max_keepalive_connections=16,
                    max_connections=32,
                    keepalive_expiry=60.0,
                )
            )
        return self._http_pool

    async def close(self) -> None:
        """Close persistent HTTP pool cleanly on shutdown."""
        if self._http_pool is not None and not self._http_pool.is_closed:
            try:
                await self._http_pool.aclose()
            except Exception:
                pass
        self._http_pool = None

    def reload_settings(self, settings: Settings) -> None:
        self.settings = settings
        self._peer_cache_ts = 0.0

    def get_pairing_info(self) -> dict[str, Any]:
        """Return non-secret LAN pairing details for connecting another Omarchy machine or PhoneBox."""
        cfg = self.settings.node
        lan_ip = get_lan_ip()
        return {
            "node_id": cfg.id,
            "node_name": cfg.name,
            "role": cfg.role,
            "hostname": socket.gethostname(),
            "lan_ip": lan_ip,
            "port": cfg.port,
            "url": f"http://{lan_ip}:{cfg.port}",
            "discovery_port": MESH_DISCOVERY_PORT,
            "has_local_llm": bool(self.settings.has_local_llm),
            "local_llm_url": self.settings.effective_local_llm_url if self.settings.has_local_llm else "",
            "peers_count": len(cfg.peers),
            "token_hint": "~/.config/jarvis-phonebox/token",
            "setup_command": "bash scripts/setup_qwen_pc.sh",
        }

    def _peer_token(self, peer: PeerNodeConfig) -> str:
        if peer.token_env:
            val = os.getenv(peer.token_env, "").strip()
            if val:
                return val
        if self.settings.mesh_token:
            return self.settings.mesh_token
        return _default_local_token()

    def _peer_headers(self, peer: PeerNodeConfig) -> dict[str, str]:
        tok = self._peer_token(peer)
        hdrs = {"Content-Type": "application/json"}
        if tok:
            hdrs["Authorization"] = f"Bearer {tok}"
        return hdrs

    def local_node_info(
        self,
        *,
        llm_status: dict[str, Any] | None = None,
        theme: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        cfg = self.settings.node
        caps = ["desktop_control", "voice", "omarchy"]
        if self.settings.has_local_llm:
            caps.append("local_llm")
        return {
            "id": cfg.id,
            "name": cfg.name,
            "role": cfg.role,
            "hostname": socket.gethostname(),
            "is_local": True,
            "online": True,
            "latency_ms": 0.0,
            "url": f"http://127.0.0.1:{cfg.port}",
            "capabilities": caps,
            "telemetry": _collect_local_telemetry(),
            "llm": llm_status or {},
            "theme_preset": (theme or {}).get("preset", self.settings.ui.theme),
            "ts": int(time.time() * 1000),
        }

    def resolve_peer(self, target: str | None) -> PeerNodeConfig | None:
        """Resolve a target string by peer id, name, or Russian/English alias."""
        if not target:
            return None
        needle = target.strip().lower()
        if not needle or needle in _LOCAL_TARGETS or needle == self.settings.node.id.lower():
            return None
        for peer in self.settings.node.peers:
            if not peer.enabled:
                continue
            candidates = {
                peer.id.lower(),
                peer.name.lower(),
                *(a.lower() for a in peer.aliases),
            }
            if needle in candidates:
                return peer
            # Handle common Russian locative forms ("компе" -> "комп", "ноутбуке" -> "ноутбук")
            if len(needle) >= 3 and any(
                needle.startswith(c) or c.startswith(needle[: max(3, len(needle) - 1)])
                for c in candidates
                if len(c) >= 3
            ):
                return peer
        return None

    def extract_target_device(self, text: str) -> tuple[str | None, str]:
        """Detect natural-language target device prefix like 'на компе открой стим'.

        Only routes to a remote peer if that peer is actually configured & enabled!
        Returns (target_id_or_'all'_or_None, remaining_command).
        """
        raw = text.strip()
        if not raw or not any(p.enabled for p in self.settings.node.peers):
            return None, raw

        m_all = re.match(
            r"^(?:на\s+всех\s+устройствах|везде|на\s+обоих\s+(?:устройствах|пк))\s*[:,—-]?\s+(.+)$",
            raw,
            re.IGNORECASE,
        )
        if m_all:
            return "all", m_all.group(1).strip()

        m = _PREFIX_TARGET_RE.match(raw)
        if not m:
            return None, raw

        cand = m.group(1).strip().lower()
        rest = m.group(2).strip()
        if not rest:
            return None, raw

        # Check explicit local alias first so "на ноутбуке ..." runs locally on laptop
        local_aliases = {self.settings.node.id.lower(), self.settings.node.name.lower()}
        if self.settings.node.id.lower() == "laptop":
            local_aliases.update({"ноут", "ноуте", "ноутбук", "ноутбуке", "laptop"})
        elif self.settings.node.id.lower() in ("pc", "desktop"):
            local_aliases.update({"пк", "комп", "компе", "компьютер", "компьютере", "pc", "desktop"})
        if cand in local_aliases:
            return "local", rest

        peer = self.resolve_peer(cand)
        if peer is not None:
            return peer.id, rest

        return None, raw

    async def _probe_peer(self, peer: PeerNodeConfig) -> dict[str, Any]:
        base = _normalize_peer_url(peer.url)
        base_entry: dict[str, Any] = {
            "id": peer.id,
            "name": peer.name,
            "url": base,
            "aliases": list(peer.aliases),
            "capabilities": list(peer.capabilities),
            "enabled": peer.enabled,
            "is_local": False,
            "online": False,
            "latency_ms": None,
            "telemetry": {},
            "llm": {},
            "error": "",
        }
        if not peer.enabled or not base:
            return base_entry

        t0 = time.perf_counter()
        timeout = httpx.Timeout(connect=1.5, read=2.5, write=2.0, pool=2.0)
        try:
            client = self._get_http_pool()
            resp = await client.get(
                f"{base}/api/mesh/info",
                headers=self._peer_headers(peer),
                timeout=timeout,
            )
            ms = round((time.perf_counter() - t0) * 1000.0, 1)
            if resp.status_code == 200:
                data = resp.json()
                base_entry.update(
                    {
                        "online": True,
                        "latency_ms": ms,
                        "hostname": data.get("hostname", ""),
                        "role": data.get("role", "node"),
                        "telemetry": data.get("telemetry") or {},
                        "llm": data.get("llm") or {},
                        "capabilities": data.get("capabilities") or list(peer.capabilities),
                        "theme_preset": data.get("theme_preset", ""),
                    }
                )
            else:
                base_entry["error"] = f"HTTP {resp.status_code}"
        except Exception as exc:
            base_entry["error"] = str(exc)[:100]
        return base_entry

    async def list_nodes(
        self,
        *,
        force_refresh: bool = False,
        llm_status: dict[str, Any] | None = None,
        theme: dict[str, str] | None = None,
    ) -> list[dict[str, Any]]:
        nodes = [self.local_node_info(llm_status=llm_status, theme=theme)]
        peers = [p for p in self.settings.node.peers if p.enabled]
        if not peers:
            return nodes

        now = time.monotonic()
        if force_refresh or (now - self._peer_cache_ts) > self._cache_ttl or not self._peer_cache:
            results = await asyncio.gather(*(self._probe_peer(p) for p in peers), return_exceptions=True)
            new_cache: dict[str, dict[str, Any]] = {}
            for p, res in zip(peers, results):
                if isinstance(res, dict):
                    new_cache[p.id] = res
            self._peer_cache = new_cache
            self._peer_cache_ts = now

        for p in peers:
            if p.id in self._peer_cache:
                nodes.append(self._peer_cache[p.id])
        return nodes

    async def dispatch_command(
        self,
        target: str,
        text: str,
        *,
        source: str = "mesh",
    ) -> dict[str, Any]:
        """Dispatch a command to a remote peer node (or all peers)."""
        t_low = target.strip().lower()
        if t_low in _ALL_TARGETS:
            peers = [p for p in self.settings.node.peers if p.enabled]
            if not peers:
                return {"ok": False, "error": "Нет подключённых удалённых устройств."}
            results = await asyncio.gather(
                *(self._send_to_peer(p, text, source=source) for p in peers),
                return_exceptions=False,
            )
            ok_any = any(r.get("ok") for r in results)
            summary = "; ".join(
                f"{r.get('node_name')}: {r.get('reply') or r.get('error', 'ошибка')}" for r in results
            )
            return {"ok": ok_any, "target": "all", "reply": summary, "results": results}

        peer = self.resolve_peer(target)
        if peer is None:
            return {"ok": False, "error": f"Устройство «{target}» не найдено в списке Mesh."}
        return await self._send_to_peer(peer, text, source=source)

    async def _send_to_peer(self, peer: PeerNodeConfig, text: str, *, source: str) -> dict[str, Any]:
        base = _normalize_peer_url(peer.url)
        timeout = httpx.Timeout(connect=2.5, read=45.0, write=5.0, pool=5.0)
        try:
            client = self._get_http_pool()
            resp = await client.post(
                f"{base}/api/mesh/command",
                headers=self._peer_headers(peer),
                timeout=timeout,
                json={
                    "text": text,
                    "source": f"mesh:{self.settings.node.id}:{source}",
                    "origin_node": self.settings.node.id,
                    "target": "local",
                },
            )
            data = resp.json() if resp.content else {}
            if resp.status_code >= 400:
                return {
                    "ok": False,
                    "node_id": peer.id,
                    "node_name": peer.name,
                    "error": data.get("error") or f"HTTP {resp.status_code}",
                }
            return {
                "ok": True,
                "node_id": peer.id,
                "node_name": peer.name,
                "reply": str(data.get("reply") or data.get("text") or "Выполнено, сэр."),
                "tier": data.get("tier", "MESH"),
                "tools": data.get("tools") or [],
            }
        except Exception as exc:
            log.warning("Mesh dispatch to %s (%s) failed: %s", peer.id, base, exc)
            return {
                "ok": False,
                "node_id": peer.id,
                "node_name": peer.name,
                "error": f"Нет связи с {peer.name}: {exc}",
            }

    async def _push_theme_to_peer(self, peer: PeerNodeConfig, theme: dict[str, str]) -> str | None:
        base = _normalize_peer_url(peer.url)
        if not base:
            return None
        timeout = httpx.Timeout(connect=1.5, read=3.0, write=2.0, pool=2.0)
        try:
            client = self._get_http_pool()
            resp = await client.post(
                f"{base}/api/mesh/theme",
                headers=self._peer_headers(peer),
                timeout=timeout,
                json={"theme": theme, "propagate": False, "origin_node": self.settings.node.id},
            )
            if 200 <= resp.status_code < 300:
                return peer.id
        except Exception as exc:
            log.debug("Theme sync to peer %s skipped: %s", peer.id, exc)
        return None

    async def broadcast_theme(self, theme: dict[str, str]) -> list[str]:
        """Push unified Stark theme to all enabled remote peer nodes (non-looping)."""
        if not self.settings.node.sync_theme_to_peers:
            return []
        peers = [p for p in self.settings.node.peers if p.enabled]
        if not peers:
            return []
        results = await asyncio.gather(*(self._push_theme_to_peer(p, theme) for p in peers), return_exceptions=True)
        return [r for r in results if isinstance(r, str)]

    async def sync_note_to_peers(self, title: str, content: str, tags: str = "") -> list[str]:
        if not self.settings.node.sync_memory_to_peers:
            return []
        peers = [p for p in self.settings.node.peers if p.enabled]
        if not peers:
            return []

        async def _push(peer: PeerNodeConfig) -> str | None:
            base = _normalize_peer_url(peer.url)
            if not base:
                return None
            timeout = httpx.Timeout(connect=1.5, read=4.0, write=2.0, pool=2.0)
            try:
                client = self._get_http_pool()
                resp = await client.post(
                    f"{base}/api/mesh/memory/sync",
                    headers=self._peer_headers(peer),
                    timeout=timeout,
                    json={
                        "kind": "note",
                        "title": title,
                        "content": content,
                        "tags": tags,
                        "origin_node": self.settings.node.id,
                    },
                )
                if 200 <= resp.status_code < 300:
                    return peer.id
            except Exception:
                pass
            return None

        results = await asyncio.gather(*(_push(p) for p in peers), return_exceptions=True)
        return [r for r in results if isinstance(r, str)]

    async def push_clipboard(self, target: str, text: str) -> dict[str, Any]:
        peer = self.resolve_peer(target)
        if peer is None:
            return {"ok": False, "error": f"Устройство «{target}» не найдено."}
        base = _normalize_peer_url(peer.url)
        timeout = httpx.Timeout(connect=2.0, read=5.0, write=3.0, pool=3.0)
        try:
            client = self._get_http_pool()
            resp = await client.post(
                f"{base}/api/mesh/clipboard",
                headers=self._peer_headers(peer),
                timeout=timeout,
                json={"text": text, "origin_node": self.settings.node.id},
            )
            if 200 <= resp.status_code < 300:
                return {"ok": True, "node_name": peer.name, "length": len(text)}
            return {"ok": False, "error": f"HTTP {resp.status_code}"}
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def pull_clipboard(self, target: str, *, write_local: bool = True) -> dict[str, Any]:
        """Pull clipboard text from a remote peer and optionally copy it to the local clipboard."""
        peer = self.resolve_peer(target)
        if peer is None:
            return {"ok": False, "error": f"Устройство «{target}» не найдено."}
        base = _normalize_peer_url(peer.url)
        timeout = httpx.Timeout(connect=2.0, read=5.0, write=3.0, pool=3.0)
        try:
            client = self._get_http_pool()
            resp = await client.get(
                f"{base}/api/mesh/clipboard",
                headers=self._peer_headers(peer),
                timeout=timeout,
            )
            if not (200 <= resp.status_code < 300):
                return {"ok": False, "error": f"HTTP {resp.status_code}"}
            data = resp.json() if resp.content else {}
            text = str(data.get("text") or "")
            if not text:
                return {"ok": False, "node_name": peer.name, "error": f"Буфер обмена на {peer.name} пуст."}
            copied = write_local_clipboard(text) if write_local else False
            return {
                "ok": True,
                "node_id": peer.id,
                "node_name": peer.name,
                "text": text,
                "length": len(text),
                "copied": copied,
            }
        except Exception as exc:
            return {"ok": False, "error": str(exc)}

    async def heartbeat_tick(
        self,
        *,
        llm_client: Any = None,
        theme: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        """Probe enabled peers; auto-heal Qwen cooldown and sync theme when a peer comes online.

        Zero-cost no-op when no remote peers are configured.
        """
        peers = [p for p in self.settings.node.peers if p.enabled]
        if not peers:
            return {"checked": 0, "came_online": [], "went_offline": []}

        results = await asyncio.gather(*(self._probe_peer(p) for p in peers), return_exceptions=True)
        came_online: list[str] = []
        went_offline: list[str] = []
        new_cache: dict[str, dict[str, Any]] = {}

        for peer, res in zip(peers, results):
            if not isinstance(res, dict):
                continue
            new_cache[peer.id] = res
            is_online = bool(res.get("online"))
            was_online = self._peer_online_state.get(peer.id, False)
            self._peer_online_state[peer.id] = is_online

            if is_online and not was_online:
                came_online.append(peer.id)
                log.info("Mesh peer %s (%s) came online (%.1f ms)", peer.id, peer.name, res.get("latency_ms") or 0.0)
                if llm_client is not None and hasattr(llm_client, "clear_provider_cooldown"):
                    llm_client.clear_provider_cooldown()
                if theme and self.settings.node.sync_theme_to_peers:
                    await self._push_theme_to_peer(peer, theme)
            elif not is_online and was_online:
                went_offline.append(peer.id)
                log.info("Mesh peer %s (%s) went offline", peer.id, peer.name)

        self._peer_cache = new_cache
        self._peer_cache_ts = time.monotonic()
        return {"checked": len(peers), "came_online": came_online, "went_offline": went_offline}

    async def discover_lan_nodes(
        self,
        *,
        timeout_sec: float = 1.5,
        port: int = MESH_DISCOVERY_PORT,
        target_hosts: list[str] | None = None,
        include_self: bool = False,
    ) -> list[dict[str, Any]]:
        """Discover J.A.R.V.I.S. nodes on the local network via non-secret UDP broadcast."""
        loop = asyncio.get_running_loop()
        local_ip = get_lan_ip()
        local_id = self.settings.node.id.lower()
        existing_ids = {p.id.lower() for p in self.settings.node.peers}
        existing_urls = {_normalize_peer_url(p.url) for p in self.settings.node.peers}
        found: dict[str, dict[str, Any]] = {}

        class _ClientProto(asyncio.DatagramProtocol):
            def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
                if len(data) > 2048:
                    return
                try:
                    msg = json.loads(data.decode("utf-8", errors="ignore"))
                except Exception:
                    return
                if not isinstance(msg, dict) or msg.get("type") != "jarvis_node":
                    return
                sender_ip = addr[0]
                node_id = str(msg.get("id") or "node").strip()
                node_port = int(msg.get("port") or 8777)
                if not include_self and node_id.lower() == local_id and sender_ip in ("127.0.0.1", local_ip):
                    return
                url = f"http://{sender_ip}:{node_port}"
                key = f"{node_id.lower()}@{sender_ip}:{node_port}"
                found[key] = {
                    "id": node_id,
                    "name": str(msg.get("name") or node_id.upper()),
                    "role": str(msg.get("role") or "node"),
                    "hostname": str(msg.get("hostname") or ""),
                    "ip": sender_ip,
                    "port": node_port,
                    "url": url,
                    "has_local_llm": bool(msg.get("has_local_llm")),
                    "local_llm_url": str(msg.get("local_llm_url") or ""),
                    "local_llm_model": str(msg.get("local_llm_model") or ""),
                    "already_paired": (node_id.lower() in existing_ids) or (url in existing_urls),
                }

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.setblocking(False)
        sock.bind(("0.0.0.0", 0))

        transport, _ = await loop.create_datagram_endpoint(_ClientProto, sock=sock)
        payload = json.dumps({"type": "jarvis_discover", "from": self.settings.node.id}).encode("utf-8")
        destinations = [(h, port) for h in (target_hosts or ["255.255.255.255"])]
        try:
            for dest in destinations:
                try:
                    transport.sendto(payload, dest)
                except OSError:
                    pass
            await asyncio.sleep(min(0.35, timeout_sec * 0.4))
            for dest in destinations:
                try:
                    transport.sendto(payload, dest)
                except OSError:
                    pass
            await asyncio.sleep(max(0.1, timeout_sec - min(0.35, timeout_sec * 0.4)))
        finally:
            transport.close()

        return sorted(found.values(), key=lambda x: (not x["has_local_llm"], x["name"]))

    def upsert_peer(
        self,
        *,
        peer_id: str,
        name: str,
        url: str,
        aliases: list[str] | None = None,
        capabilities: list[str] | None = None,
        token_env: str = "",
        enabled: bool = True,
    ) -> PeerNodeConfig:
        clean_id = re.sub(r"[^a-zA-Z0-9_-]", "", peer_id.strip().lower()) or "pc"
        clean_url = _normalize_peer_url(url)
        new_peer = PeerNodeConfig(
            id=clean_id,
            name=name.strip() or clean_id.upper(),
            url=clean_url,
            token_env=token_env.strip(),
            aliases=[a.strip().lower() for a in (aliases or []) if a.strip()],
            capabilities=[c.strip().lower() for c in (capabilities or []) if c.strip()],
            enabled=enabled,
        )
        updated: list[PeerNodeConfig] = []
        replaced = False
        for existing in self.settings.node.peers:
            if existing.id.lower() == clean_id:
                updated.append(new_peer)
                replaced = True
            else:
                updated.append(existing)
        if not replaced:
            updated.append(new_peer)
        self.settings.node.peers = updated
        save_settings(self.settings)
        self._peer_cache_ts = 0.0
        return new_peer

    def remove_peer(self, peer_id: str) -> bool:
        clean_id = peer_id.strip().lower()
        before = len(self.settings.node.peers)
        self.settings.node.peers = [p for p in self.settings.node.peers if p.id.lower() != clean_id]
        if len(self.settings.node.peers) != before:
            save_settings(self.settings)
            self._peer_cache.pop(clean_id, None)
            self._peer_cache_ts = 0.0
            return True
        return False


def read_local_clipboard() -> str:
    """Read current Wayland clipboard text safely."""
    try:
        out = subprocess.check_output(["wl-paste", "--no-newline"], text=True, timeout=2.0)
        return out
    except Exception:
        return ""


def write_local_clipboard(text: str) -> bool:
    """Write text to Wayland clipboard safely."""
    try:
        proc = subprocess.Popen(["wl-copy"], stdin=subprocess.PIPE)
        proc.communicate(input=text.encode("utf-8"), timeout=2.0)
        return proc.returncode == 0
    except Exception:
        return False


class MeshDiscoveryResponder:
    """Lightweight non-secret UDP LAN responder so other Omarchy machines find this node in 1 click."""

    def __init__(self, settings: Settings, port: int = MESH_DISCOVERY_PORT) -> None:
        self.settings = settings
        self.port = port
        self._transport: asyncio.DatagramTransport | None = None

    def reload_settings(self, settings: Settings) -> None:
        self.settings = settings

    async def start(self) -> bool:
        if self._transport is not None:
            return True
        loop = asyncio.get_running_loop()
        parent = self

        class _ResponderProto(asyncio.DatagramProtocol):
            def connection_made(self, transport: asyncio.BaseTransport) -> None:
                self.transport = transport

            def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
                if len(data) > 1024:
                    return
                try:
                    msg = json.loads(data.decode("utf-8", errors="ignore"))
                except Exception:
                    return
                if not isinstance(msg, dict) or msg.get("type") != "jarvis_discover":
                    return
                cfg = parent.settings.node
                reply = {
                    "type": "jarvis_node",
                    "id": cfg.id,
                    "name": cfg.name,
                    "role": cfg.role,
                    "port": cfg.port,
                    "hostname": socket.gethostname(),
                    "has_local_llm": bool(parent.settings.has_local_llm),
                    "local_llm_url": (
                        parent.settings.effective_local_llm_url if parent.settings.has_local_llm else ""
                    ),
                    "local_llm_model": (
                        parent.settings.effective_local_llm_model if parent.settings.has_local_llm else ""
                    ),
                }
                try:
                    self.transport.sendto(json.dumps(reply, ensure_ascii=False).encode("utf-8"), addr)
                except OSError:
                    pass

        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        if hasattr(socket, "SO_REUSEPORT"):
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEPORT, 1)
            except OSError:
                pass
        sock.setblocking(False)
        try:
            sock.bind(("0.0.0.0", self.port))
            transport, _ = await loop.create_datagram_endpoint(_ResponderProto, sock=sock)
            self._transport = transport
            log.info("Mesh UDP LAN discovery responder listening on 0.0.0.0:%d", self.port)
            return True
        except OSError as exc:
            sock.close()
            log.debug("Mesh UDP discovery port %d unavailable (non-fatal): %s", self.port, exc)
            return False

    def stop(self) -> None:
        if self._transport is not None:
            try:
                self._transport.close()
            except Exception:
                pass
            self._transport = None

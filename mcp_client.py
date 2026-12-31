"""Kalfa için sıfır ek bağımlılıklı stdio MCP (Model Context Protocol) istemcisi."""
import json
import os
import subprocess
import threading
from pathlib import Path

HOME = Path(os.environ.get("KALFA_HOME", Path.home() / ".kalfa"))


def load_mcp_config(root: Path) -> dict:
    """~/.kalfa/mcp.json ve <proje>/.kalfa/mcp.json içindeki mcpServers tanımlarını birleştir."""
    merged = {}
    for p in (HOME / "mcp.json", root / ".kalfa" / "mcp.json"):
        if not p.is_file():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        servers = data.get("mcpServers") if isinstance(data, dict) else None
        if isinstance(servers, dict):
            for name, cfg in servers.items():
                if isinstance(cfg, dict) and cfg.get("command"):
                    merged[str(name)] = cfg
    return merged


def has_mcp_config(root: Path) -> bool:
    return any(p.is_file() for p in (HOME / "mcp.json", root / ".kalfa" / "mcp.json"))


class _StdioServer:
    def __init__(self, name: str, cfg: dict, cwd: Path):
        self.name = name
        self.cfg = cfg
        self.cwd = cwd
        self.proc = None
        self._lock = threading.Lock()
        self._seq = 0
        self.tools = []

    def start(self, timeout: float = 10.0):
        cmd = [str(self.cfg["command"]), *(str(a) for a in (self.cfg.get("args") or ()))]
        env = os.environ.copy()
        for k, v in (self.cfg.get("env") or {}).items():
            env[str(k)] = str(v)
        cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(self.cwd),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
            creationflags=cflags,
        )
        self.request(
            "initialize",
            {
                "protocolVersion": "2024-11-05",
                "capabilities": {},
                "clientInfo": {"name": "kalfa", "version": "0.8.0"},
            },
            timeout=timeout,
        )
        self.notify("notifications/initialized")
        res = self.request("tools/list", {}, timeout=timeout)
        self.tools = [t for t in (res.get("tools") or ()) if isinstance(t, dict) and t.get("name")]

    def notify(self, method: str, params=None):
        if not self.proc or not self.proc.stdin or self.proc.poll() is not None:
            return
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        with self._lock:
            self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()

    def request(self, method: str, params=None, timeout: float = 30.0) -> dict:
        if not self.proc or not self.proc.stdin or not self.proc.stdout or self.proc.poll() is not None:
            raise RuntimeError(f"MCP sunucusu çalışmıyor: {self.name}")
        with self._lock:
            self._seq += 1
            req_id = self._seq
            msg = {"jsonrpc": "2.0", "id": req_id, "method": method}
            if params is not None:
                msg["params"] = params
            self.proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
            while True:
                line = self.proc.stdout.readline()
                if not line:
                    raise RuntimeError(f"MCP sunucusu yanıt vermeden kapandı: {self.name}")
                line = line.strip()
                if not line:
                    continue
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if data.get("id") != req_id:
                    continue
                if "error" in data and data["error"]:
                    err = data["error"]
                    raise RuntimeError(f"MCP hatası ({self.name}): {err.get('message', err)}")
                return data.get("result") or {}

    def call_tool(self, tool_name: str, arguments: dict) -> str:
        res = self.request("tools/call", {"name": tool_name, "arguments": arguments or {}})
        parts = []
        for item in res.get("content") or ():
            if isinstance(item, dict):
                if item.get("type") == "text":
                    parts.append(str(item.get("text") or ""))
                elif "text" in item:
                    parts.append(str(item["text"]))
                else:
                    parts.append(json.dumps(item, ensure_ascii=False))
            else:
                parts.append(str(item))
        out = "\n".join(parts).strip() or "(empty MCP result)"
        return f"MCP error: {out}" if res.get("isError") else out

    def close(self):
        if self.proc is None:
            return
        try:
            if self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
        except OSError:
            pass
        self.proc = None


class MCPManager:
    """Birden fazla stdio MCP sunucusunu yönetir ve araçları OpenAI şemasına çevirir."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()
        self.servers: dict[str, _StdioServer] = {}
        self.errors: dict[str, str] = {}
        self._tool_map: dict[str, tuple[str, str]] = {}  # exposed_name -> (server, real_name)

    def connect_all(self) -> int:
        self.close_all()
        cfgs = load_mcp_config(self.root)
        for name, cfg in cfgs.items():
            srv = _StdioServer(name, cfg, self.cwd_for(cfg))
            try:
                srv.start()
                self.servers[name] = srv
                for t in srv.tools:
                    exposed = self._safe_tool_name(name, t["name"])
                    self._tool_map[exposed] = (name, t["name"])
            except Exception as e:
                srv.close()
                self.errors[name] = f"{type(e).__name__}: {e}"
        return len(self._tool_map)

    def cwd_for(self, cfg: dict) -> Path:
        raw = cfg.get("cwd")
        return Path(raw).resolve() if raw else self.root

    @staticmethod
    def _safe_tool_name(server: str, tool_name: str) -> str:
        s = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in server)
        t = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in tool_name)
        return f"mcp__{s}__{t}"[:64]

    def tool_defs(self) -> list[dict]:
        defs = []
        for sname, srv in self.servers.items():
            for t in srv.tools:
                exposed = self._safe_tool_name(sname, t["name"])
                schema = t.get("inputSchema") if isinstance(t.get("inputSchema"), dict) else {"type": "object", "properties": {}}
                defs.append({
                    "type": "function",
                    "function": {
                        "name": exposed,
                        "description": f"[MCP:{sname}] {t.get('description') or t['name']}"[:240],
                        "parameters": schema,
                    },
                })
        return defs

    def handles(self, tool_name: str) -> bool:
        return tool_name in self._tool_map

    def call(self, exposed_name: str, arguments: dict) -> str:
        if exposed_name not in self._tool_map:
            return f"Error: unknown MCP tool {exposed_name}"
        sname, real_name = self._tool_map[exposed_name]
        return self.servers[sname].call_tool(real_name, arguments)

    def status_rows(self) -> list[tuple[str, str, int, str]]:
        rows = [(name, "bağlı", len(srv.tools), "") for name, srv in self.servers.items()]
        rows.extend((name, "hata", 0, err) for name, err in self.errors.items())
        return rows

    def close_all(self):
        for srv in self.servers.values():
            srv.close()
        self.servers.clear()
        self.errors.clear()
        self._tool_map.clear()

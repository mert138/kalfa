"""Kalfa uzantı sistemi: Hooks, Skills, özel slash komutları ve MCP hazır şablonları."""
import json
import os
import re
import subprocess
from pathlib import Path

HOME = Path(os.environ.get("KALFA_HOME", Path.home() / ".kalfa"))
_FRONTMATTER_RE = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.S)

MCP_PRESETS = {
    "filesystem": {
        "desc": "Yerel dosya sistemi erişimi (Node/npx)",
        "cfg": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-filesystem", "."]},
    },
    "memory": {
        "desc": "Kalıcı bilgi grafiği hafızası (Node/npx)",
        "cfg": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-memory"]},
    },
    "fetch": {
        "desc": "Web sayfası çekme aracı (uvx/Python)",
        "cfg": {"command": "uvx", "args": ["mcp-server-fetch"]},
    },
    "git": {
        "desc": "Git deposu araçları (uvx/Python)",
        "cfg": {"command": "uvx", "args": ["mcp-server-git", "--repository", "."]},
    },
    "github": {
        "desc": "GitHub API araçları (GITHUB_PERSONAL_ACCESS_TOKEN gerekir)",
        "cfg": {"command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"]},
    },
    "sqlite": {
        "desc": "SQLite veritabanı sorgulama (uvx/Python)",
        "cfg": {"command": "uvx", "args": ["mcp-server-sqlite", "--db-path", "data.db"]},
    },
}


_HOOKS_CACHE: dict[str, tuple[tuple, dict]] = {}
_SKILLS_CACHE: dict[str, tuple[tuple, dict]] = {}
_CMDS_CACHE: dict[str, tuple[tuple, dict]] = {}


def _stat_sig(paths):
    sig = []
    for p in paths:
        try:
            st = p.stat()
            sig.append((str(p), st.st_mtime_ns, st.st_size))
        except OSError:
            sig.append((str(p), 0, 0))
    return tuple(sig)


# ---------------- Hooks ----------------
def load_hooks(root: Path) -> dict[str, list[dict]]:
    """~/.kalfa/hooks.json ve <proje>/.kalfa/hooks.json içindeki hook'ları birleştir (mtime önbellekli)."""
    paths = (HOME / "hooks.json", root / ".kalfa" / "hooks.json")
    sig = _stat_sig(paths)
    key = str(root)
    if (hit := _HOOKS_CACHE.get(key)) and hit[0] == sig:
        return hit[1]
    merged: dict[str, list[dict]] = {}
    for p in paths:
        if not p.is_file():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        for event, entries in data.items():
            if not isinstance(entries, list):
                continue
            for item in entries:
                if isinstance(item, str) and item.strip():
                    merged.setdefault(event, []).append({"command": item.strip(), "match": ""})
                elif isinstance(item, dict) and item.get("command"):
                    merged.setdefault(event, []).append({
                        "command": str(item["command"]).strip(),
                        "match": str(item.get("match") or "").strip(),
                    })
    _HOOKS_CACHE[key] = (sig, merged)
    return merged


def run_hooks(hooks: dict, event: str, root: Path, tool_name: str = "", path_hint: str = "", payload: dict | None = None) -> tuple[bool, str]:
    """Olay için eşleşen hook komutlarını çalıştırır. (izin_verildi_mi, çıktı_mesajı) döner."""
    entries = hooks.get(event) or ()
    if not entries:
        return True, ""
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    env["KALFA_EVENT"] = event
    env["KALFA_TOOL"] = tool_name
    env["KALFA_PATH"] = path_hint
    stdin_data = json.dumps(payload or {"event": event, "tool": tool_name, "path": path_hint}, ensure_ascii=False)
    notes = []
    for item in entries:
        pat = item.get("match") or ""
        if pat and tool_name and not re.search(pat, tool_name, re.I):
            continue
        try:
            p = subprocess.run(
                item["command"],
                shell=True,
                cwd=root,
                input=stdin_data,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=30,
                env=env,
            )
        except subprocess.TimeoutExpired:
            notes.append(f"[hook timeout] {item['command']}")
            continue
        out = ((p.stdout or "") + (p.stderr or "")).strip()
        if p.returncode != 0:
            msg = out[:600] or f"exit code {p.returncode}"
            if event == "pre_tool":
                return False, f"Blocked by pre_tool hook ({item['command']}): {msg}"
            notes.append(f"[hook {event} fail] {msg}")
        elif out:
            notes.append(f"[hook {event}] {out[:400]}")
    return True, "\n".join(notes)


# ---------------- Skills & özel komutlar ----------------
def _parse_frontmatter(text: str, fallback_name: str) -> tuple[str, str, str]:
    m = _FRONTMATTER_RE.match(text)
    if not m:
        first_line = next((ln.strip("# ").strip() for ln in text.splitlines() if ln.strip()), "")
        return fallback_name, first_line[:120], text.strip()
    meta_raw, body = m.group(1), m.group(2).strip()
    name, desc = fallback_name, ""
    for line in meta_raw.splitlines():
        if ":" in line:
            k, _, v = line.partition(":")
            k, v = k.strip().lower(), v.strip().strip("\"'")
            if k == "name" and v:
                name = v
            elif k == "description" and v:
                desc = v
    return name, desc[:140], body


def discover_skills(root: Path) -> dict[str, dict]:
    """~/.kalfa/skills/*/SKILL.md ve <proje>/.kalfa/skills/*/SKILL.md dosyalarını tara (mtime önbellekli)."""
    bases = (HOME / "skills", root / ".kalfa" / "skills")
    files = []
    for base in bases:
        if base.is_dir():
            files.extend(sorted(base.glob("*/SKILL.md")))
    sig = _stat_sig(files)
    key = str(root)
    if (hit := _SKILLS_CACHE.get(key)) and hit[0] == sig:
        return hit[1]
    skills = {}
    for p in files:
        try:
            raw = p.read_text(encoding="utf-8")
        except OSError:
            continue
        name, desc, body = _parse_frontmatter(raw, p.parent.name)
        skills[name.lower()] = {"name": name, "description": desc, "path": str(p), "body": body}
    _SKILLS_CACHE[key] = (sig, skills)
    return skills


def discover_custom_commands(root: Path) -> dict[str, dict]:
    """~/.kalfa/commands/*.md ve <proje>/.kalfa/commands/*.md dosyalarını tara (mtime önbellekli)."""
    bases = (HOME / "commands", root / ".kalfa" / "commands")
    files = []
    for base in bases:
        if base.is_dir():
            files.extend(sorted(base.glob("*.md")))
    sig = _stat_sig(files)
    key = str(root)
    if (hit := _CMDS_CACHE.get(key)) and hit[0] == sig:
        return hit[1]
    cmds = {}
    for p in files:
        try:
            raw = p.read_text(encoding="utf-8")
        except OSError:
            continue
        name, desc, body = _parse_frontmatter(raw, p.stem)
        cmds["/" + p.stem.lower()] = {"name": p.stem, "description": desc, "path": str(p), "body": body}
    _CMDS_CACHE[key] = (sig, cmds)
    return cmds


def format_skills_index(skills: dict) -> str:
    if not skills:
        return ""
    lines = ["## Mevcut Skills (gerektiğinde load_skill aracıyla yükle)"]
    for s in skills.values():
        desc = f": {s['description']}" if s.get("description") else ""
        lines.append(f"- {s['name']}{desc}")
    return "\n".join(lines)


def expand_custom_command(cmd_info: dict, argument: str) -> str:
    body = cmd_info["body"]
    if "$ARGUMENTS" in body:
        return body.replace("$ARGUMENTS", argument)
    return f"{body}\n\n{argument}".strip() if argument else body


# ---------------- MCP hazır şablon ekleme ----------------
def add_mcp_preset(root: Path, preset_name: str, scope: str = "project") -> Path:
    key = preset_name.strip().lower()
    if key not in MCP_PRESETS:
        raise ValueError(f"Bilinmeyen MCP şablonu: {preset_name}. Seçenekler: {', '.join(MCP_PRESETS)}")
    target = (root / ".kalfa" / "mcp.json") if scope == "project" else (HOME / "mcp.json")
    data = {}
    if target.is_file():
        try:
            data = json.loads(target.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
    if not isinstance(data, dict):
        data = {}
    servers = data.setdefault("mcpServers", {})
    servers[key] = MCP_PRESETS[key]["cfg"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    return target

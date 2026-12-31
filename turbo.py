"""Yerel model hızlandırma: GitHub motor incelemesi, tek tıkla kurulum ve LM Studio kıyas testi."""
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import time
import zipfile
from pathlib import Path

HOME = Path(os.environ.get("KALFA_HOME", Path.home() / ".kalfa"))
ENGINES_DIR = HOME / "engines"
STATE_FILE = ENGINES_DIR / "state.json"
DEFAULT_BENCH_PROMPT = (
    "Write a concise Python function `is_prime(n: int) -> bool` with a docstring "
    "and briefly explain its time complexity in 2 short sentences."
)
ACCENT = "#ff9f43"

# İncelenen gerçek GitHub repoları (karşılaştırma tablosu + kurulum desteği)
REPOS = (
    {
        "id": "llama.cpp",
        "repo": "ggml-org/llama.cpp",
        "format": "GGUF",
        "installable": True,
        "best_for": "Tüm GPU/CPU'lar — sıfır GUI yükü, FlashAttention + KV quant + --fit",
    },
    {
        "id": "koboldcpp",
        "repo": "LostRuins/koboldcpp",
        "format": "GGUF",
        "installable": True,
        "best_for": "Tek .exe kurulum (Windows) — CUDA/Vulkan gömülü, OpenAI uyumlu",
    },
    {
        "id": "ik_llama.cpp",
        "repo": "ikawrakow/ik_llama.cpp",
        "format": "GGUF/IQ",
        "installable": False,
        "best_for": "VRAM'e sığmayan dev/MoE modellerde hibrit CPU+GPU (kaynaktan derleme)",
    },
    {
        "id": "exllamav3",
        "repo": "turboderp-org/exllamav3",
        "format": "EXL3/EXL2",
        "installable": False,
        "best_for": "NVIDIA tek kullanıcı maksimum tok/s (EXL formatı + tabbyAPI gerekir)",
    },
    {
        "id": "sglang",
        "repo": "sgl-project/sglang",
        "format": "HF/FP8",
        "installable": False,
        "best_for": "RadixAttention prefix cache — çoklu ajan sunucusu (Linux/WSL2)",
    },
)


def _http():
    import httpx
    return httpx.Client(
        timeout=httpx.Timeout(60, connect=10),
        follow_redirects=True,
        headers={"User-Agent": "kalfa/1.1.0 (https://github.com/mert138/kalfa)"},
    )


def load_state() -> dict:
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state: dict):
    ENGINES_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")


def detect_hardware() -> dict:
    """İşletim sistemi, mimari ve NVIDIA GPU bilgisini algıla."""
    sys_name = platform.system().lower()
    mach = platform.machine().lower()
    arch = "arm64" if ("arm" in mach or "aarch64" in mach) else "x64"
    hw = {"os": sys_name, "arch": arch, "gpu": None, "vram_mb": 0, "driver": ""}
    if shutil.which("nvidia-smi"):
        try:
            p = subprocess.run(
                ["nvidia-smi", "--query-gpu=name,memory.total,driver_version", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=5, stdin=subprocess.DEVNULL,
            )
            if p.returncode == 0 and p.stdout.strip():
                parts = [x.strip() for x in p.stdout.splitlines()[0].split(",")]
                if len(parts) >= 3:
                    hw["gpu"] = parts[0]
                    hw["vram_mb"] = int(float(parts[1])) if parts[1].replace(".", "").isdigit() else 0
                    hw["driver"] = parts[2]
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
    return hw


def _driver_major(driver: str) -> int:
    m = re.match(r"(\d+)", str(driver or ""))
    return int(m.group(1)) if m else 0


def pick_llama_assets(assets: list, hw: dict) -> tuple[list[dict], str]:
    """GitHub release varlıklarından donanıma en uygun llama.cpp zip(lerini) seç."""
    by_name = {a["name"]: a for a in assets if isinstance(a, dict) and a.get("name")}
    names = list(by_name)
    os_tok = "win" if hw["os"] == "windows" else ("macos" if hw["os"] == "darwin" else "ubuntu")
    arch = hw["arch"]

    # Windows + NVIDIA CUDA (yeni sürücüde 13.x, aksi halde 12.4)
    if os_tok == "win" and hw.get("gpu"):
        cuda_prefs = ("13.5", "13.1", "12.8", "12.4") if _driver_major(hw.get("driver")) >= 580 else ("12.4", "12.8", "13.5")
        for ver in cuda_prefs:
            main = next((n for n in names if f"bin-win-cuda-{ver}-{arch}.zip" in n and not n.startswith("cudart")), None)
            if main:
                picked = [by_name[main]]
                rt = next((n for n in names if n.startswith("cudart-llama") and f"win-cuda-{ver}-{arch}.zip" in n), None)
                if rt:
                    picked.append(by_name[rt])
                return picked, f"CUDA {ver}"

    # Vulkan (AMD / Intel / genel GPU)
    if os_tok in ("win", "ubuntu"):
        vulk = next((n for n in names if f"bin-{os_tok}-vulkan-{arch}" in n and n.endswith((".zip", ".tar.gz"))), None)
        if vulk:
            return [by_name[vulk]], "Vulkan"

    # Apple Silicon / macOS
    if os_tok == "macos":
        mac = next((n for n in names if f"bin-macos-{arch}" in n and n.endswith((".zip", ".tar.gz"))), None)
        if mac:
            return [by_name[mac]], "Metal"

    # CPU fallback
    cpu = next((n for n in names if f"bin-{os_tok}-cpu-{arch}" in n and n.endswith((".zip", ".tar.gz"))), None)
    if cpu:
        return [by_name[cpu]], "CPU"
    return [], ""


def pick_kobold_asset(assets: list, hw: dict) -> tuple[dict | None, str]:
    by_name = {a["name"]: a for a in assets if isinstance(a, dict) and a.get("name")}
    if hw["os"] == "windows":
        want = "koboldcpp.exe" if hw.get("gpu") else "koboldcpp-nocuda.exe"
        if want in by_name:
            return by_name[want], ("CUDA/Vulkan" if hw.get("gpu") else "CPU")
    elif hw["os"] == "linux":
        want = "koboldcpp-linux-x64" if hw.get("gpu") else "koboldcpp-linux-x64-nocuda"
        if want in by_name:
            return by_name[want], ("CUDA/Vulkan" if hw.get("gpu") else "CPU")
    elif hw["os"] == "darwin" and hw["arch"] == "arm64" and "koboldcpp-mac-arm64" in by_name:
        return by_name["koboldcpp-mac-arm64"], "Metal"
    return None, ""


def _safe_extract_zip(zip_path: Path, dest: Path):
    dest = dest.resolve()
    with zipfile.ZipFile(zip_path, "r") as zf:
        for member in zf.infolist():
            target = (dest / member.filename).resolve()
            if target != dest and dest not in target.parents:
                raise ValueError(f"Güvensiz arşiv yolu: {member.filename}")
        zf.extractall(dest)


def _download_with_progress(url: str, dest: Path, label: str, console):
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    from rich.progress import BarColumn, DownloadColumn, Progress, TextColumn, TransferSpeedColumn
    with _http() as client:
        with client.stream("GET", url) as r:
            r.raise_for_status()
            total = int(r.headers.get("content-length") or 0) or None
            with Progress(
                TextColumn(f"[{ACCENT}]{label}[/]"),
                BarColumn(),
                DownloadColumn(),
                TransferSpeedColumn(),
                console=console,
                transient=True,
            ) as prog:
                task = prog.add_task(label, total=total)
                with tmp.open("wb") as f:
                    for chunk in r.iter_bytes(65536):
                        f.write(chunk)
                        prog.update(task, advance=len(chunk))
    tmp.replace(dest)
    return dest


def fetch_latest_prebuilt_release(repo: str) -> dict:
    """Asset içeren en güncel GitHub release nesnesini döndürür."""
    with _http() as client:
        r = client.get(f"https://api.github.com/repos/{repo}/releases?per_page=15")
        r.raise_for_status()
        for rel in r.json():
            if isinstance(rel, dict) and len(rel.get("assets") or ()) >= 2:
                return rel
    raise RuntimeError(f"{repo} için hazır kurulum dosyası (release asset) bulunamadı.")


def find_llama_server_bin(base_dir: Path) -> Path | None:
    if not base_dir.is_dir():
        return None
    target = "llama-server.exe" if platform.system().lower() == "windows" else "llama-server"
    for p in base_dir.rglob(target):
        if p.is_file():
            return p
    return None


def install_llama_cpp(hw: dict, console) -> dict:
    """ggml-org/llama.cpp prebuilt sunucusunu ~/.kalfa/engines/llama.cpp içine kurar."""
    with console.status("ggml-org/llama.cpp en güncel sürümü kontrol ediliyor..."):
        rel = fetch_latest_prebuilt_release("ggml-org/llama.cpp")
    tag = rel.get("tag_name", "latest")
    picked, variant = pick_llama_assets(rel.get("assets") or [], hw)
    if not picked:
        raise RuntimeError(f"Donanımına uygun hazır llama.cpp paketi bulunamadı ({hw['os']}/{hw['arch']}).")

    eng_dir = ENGINES_DIR / "llama.cpp"
    if eng_dir.exists():
        shutil.rmtree(eng_dir, ignore_errors=True)
    eng_dir.mkdir(parents=True, exist_ok=True)

    for asset in picked:
        dl_path = eng_dir / asset["name"]
        size_mb = (asset.get("size") or 0) / (1024 * 1024)
        console.print(f"  [dim]İndiriliyor: {asset['name']} ({size_mb:.0f} MB)...[/]")
        _download_with_progress(asset["browser_download_url"], dl_path, asset["name"], console)
        if dl_path.suffix == ".zip":
            _safe_extract_zip(dl_path, eng_dir)
            dl_path.unlink(missing_ok=True)
        elif dl_path.name.endswith(".tar.gz"):
            import tarfile
            with tarfile.open(dl_path, "r:gz") as tf:
                dest_res = eng_dir.resolve()
                for m in tf.getmembers():
                    t = (dest_res / m.name).resolve()
                    if t != dest_res and dest_res not in t.parents:
                        raise ValueError(f"Güvensiz arşiv yolu: {m.name}")
                tf.extractall(eng_dir)
            dl_path.unlink(missing_ok=True)

    exe = find_llama_server_bin(eng_dir)
    if not exe:
        raise RuntimeError("Arşiv açıldı ama llama-server bulunamadı.")
    if hw["os"] != "windows":
        exe.chmod(exe.stat().st_mode | 0o111)
    info = {"id": "llama.cpp", "repo": "ggml-org/llama.cpp", "version": tag, "variant": variant, "binary": str(exe)}
    state = load_state()
    state["llama.cpp"] = info
    save_state(state)
    return info


def install_koboldcpp(hw: dict, console) -> dict:
    """LostRuins/koboldcpp tek dosyalık sunucusunu ~/.kalfa/engines/koboldcpp içine kurar."""
    with console.status("LostRuins/koboldcpp en güncel sürümü kontrol ediliyor..."):
        rel = fetch_latest_prebuilt_release("LostRuins/koboldcpp")
    tag = rel.get("tag_name", "latest")
    asset, variant = pick_kobold_asset(rel.get("assets") or [], hw)
    if not asset:
        raise RuntimeError(f"Donanımına uygun hazır koboldcpp paketi bulunamadı ({hw['os']}/{hw['arch']}).")
    eng_dir = ENGINES_DIR / "koboldcpp"
    eng_dir.mkdir(parents=True, exist_ok=True)
    exe = eng_dir / asset["name"]
    size_mb = (asset.get("size") or 0) / (1024 * 1024)
    console.print(f"  [dim]İndiriliyor: {asset['name']} ({size_mb:.0f} MB)...[/]")
    _download_with_progress(asset["browser_download_url"], exe, asset["name"], console)
    if hw["os"] != "windows":
        exe.chmod(exe.stat().st_mode | 0o111)
    info = {"id": "koboldcpp", "repo": "LostRuins/koboldcpp", "version": tag, "variant": variant, "binary": str(exe)}
    state = load_state()
    state["koboldcpp"] = info
    save_state(state)
    return info


def discover_gguf_models() -> list[Path]:
    """LM Studio ve yaygın klasörlerdeki yerel .gguf modellerini bul (mmproj / MTP hariç)."""
    roots = []
    lms_settings = Path.home() / ".lmstudio" / "settings.json"
    if lms_settings.is_file():
        try:
            data = json.loads(lms_settings.read_text(encoding="utf-8"))
            if d := data.get("downloadsFolder"):
                roots.append(Path(d))
        except (OSError, ValueError):
            pass
    roots.extend([
        Path.home() / ".lmstudio" / "models",
        Path.home() / ".cache" / "lm-studio" / "models",
    ])
    if platform.system().lower() == "windows":
        roots.append(Path(r"C:\lmstudio\models"))
    seen, found = set(), []
    for r in roots:
        if not r.is_dir():
            continue
        for p in r.rglob("*.gguf"):
            rp = p.resolve()
            low = p.name.lower()
            if rp in seen or low.startswith("mmproj") or "mtp-only" in low or "-00002-of-" in low:
                continue
            seen.add(rp)
            found.append(rp)
    return sorted(found, key=lambda x: x.stat().st_size)


def match_gguf_for_model(model_name: str, ggufs: list[Path]) -> Path | None:
    """LM Studio model adına (ör. qwen/qwen4-35b-a3b) en çok benzeyen GGUF dosyasını seç."""
    if not ggufs:
        return None
    tokens = [t for t in re.split(r"[/_\-\s.]+", (model_name or "").lower()) if len(t) >= 2]
    if not tokens:
        return ggufs[0]
    best, best_score = None, -1
    for g in ggufs:
        hay = str(g).lower()
        score = sum(3 if t in g.name.lower() else (2 if t in hay else 0) for t in tokens)
        if score > best_score:
            best, best_score = g, score
    return best if best_score > 0 else None


def find_free_port(preferred: int = 8080) -> int:
    for port in (preferred, *range(preferred + 1, preferred + 20)):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", port)) != 0:
                return port
    return preferred


_FLAGS_CACHE: dict[tuple[str, int], set[str]] = {}


def _probe_llama_flags(exe: Path) -> set[str]:
    try:
        key = (str(exe), exe.stat().st_mtime_ns)
    except OSError:
        key = (str(exe), 0)
    if key in _FLAGS_CACHE:
        return _FLAGS_CACHE[key]
    try:
        p = subprocess.run([str(exe), "--help"], capture_output=True, text=True, timeout=10, stdin=subprocess.DEVNULL)
        out = (p.stdout or "") + (p.stderr or "")
        flags = {f for f in ("--fit", "-fa", "--flash-attn", "--cache-type-k", "--cache-type-v", "--jinja", "--no-webui") if f in out}
    except (OSError, subprocess.SubprocessError):
        flags = set()
    _FLAGS_CACHE[key] = flags
    return flags


def build_engine_command(engine_info: dict, gguf_path: Path, port: int, ctx: int = 16000) -> list[str]:
    """Donanıma göre hız ayarlı sunucu komutunu üret."""
    exe = Path(engine_info["binary"])
    if engine_info["id"] == "koboldcpp":
        return [str(exe), "--model", str(gguf_path), "--port", str(port), "--contextsize", str(ctx),
                "--gpulayers", "99", "--flashattention", "--quiet"]
    flags = _probe_llama_flags(exe)
    cmd = [str(exe), "-m", str(gguf_path), "--host", "127.0.0.1", "--port", str(port), "-c", str(ctx)]
    if "-fa" in flags:
        cmd.extend(["-fa", "on"])
    elif "--flash-attn" in flags:
        cmd.append("--flash-attn")
    if "--cache-type-k" in flags and "--cache-type-v" in flags:
        cmd.extend(["--cache-type-k", "q8_0", "--cache-type-v", "q8_0"])
    if "--fit" in flags:
        cmd.extend(["--fit", "on"])
    else:
        cmd.extend(["-ngl", "99"])
    if "--jinja" in flags:
        cmd.append("--jinja")
    if "--no-webui" in flags:
        cmd.append("--no-webui")
    return cmd


def start_engine(engine_info: dict, gguf_path: Path, port: int | None = None, ctx: int = 16000, wait_s: int = 180):
    """Motoru arka planda başlatıp /v1/models hazır olunca (proc, base_url, model_id) döndürür."""
    port = find_free_port(port or 8080)
    cmd = build_engine_command(engine_info, gguf_path, port, ctx)
    log_path = ENGINES_DIR / f"{engine_info['id']}.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_file = log_path.open("wb")
    creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    proc = subprocess.Popen(
        cmd, stdout=log_file, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=creationflags,
    )
    base_url = f"http://127.0.0.1:{port}/v1"
    deadline = time.monotonic() + wait_s
    try:
        with _http() as client:
            while time.monotonic() < deadline:
                if proc.poll() is not None:
                    tail = ""
                    try:
                        log_file.flush()
                        tail = log_path.read_text(encoding="utf-8", errors="replace")[-600:]
                    except OSError:
                        pass
                    raise RuntimeError(f"{engine_info['id']} beklenmedik şekilde kapandı (kod {proc.returncode}).\n{tail}")
                try:
                    r = client.get(f"{base_url}/models", timeout=2)
                    if r.status_code == 200:
                        data = (r.json().get("data") or [])
                        model_id = data[0]["id"] if data and isinstance(data[0], dict) else gguf_path.stem
                        return proc, base_url, model_id
                except Exception:
                    pass
                time.sleep(0.5)
    except Exception:
        stop_engine(proc)
        raise
    stop_engine(proc)
    raise RuntimeError(f"{engine_info['id']} {wait_s} sn içinde hazır olmadı. Log: {log_path}")


def stop_engine(proc):
    if proc is None:
        return
    try:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
    except OSError:
        pass


def benchmark_url(base_url: str, model: str, api_key: str = "", prompt: str = DEFAULT_BENCH_PROMPT, max_tokens: int = 160) -> dict:
    """Aynı promptla streaming hız ölçümü yapar: TTFT (ms), tok/s, toplam süre, token sayısı."""
    url = f"{base_url.rstrip('/')}/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    body = {
        "model": model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": max_tokens,
        "temperature": 0,
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    t0 = time.perf_counter()
    first_tok_t = None
    chunks, text_parts = 0, []
    usage_tokens = None
    reported_tps = None

    with _http() as client:
        with client.stream("POST", url, json=body, headers=headers, timeout=180) as r:
            if r.status_code >= 400:
                r.read()
                raise RuntimeError(f"Sunucu hatası {r.status_code}: {r.text[:250]}")
            for line in r.iter_lines():
                if not line.startswith("data:"):
                    continue
                data = line[5:].strip()
                if data == "[DONE]":
                    break
                if not data:
                    continue
                try:
                    obj = json.loads(data)
                except ValueError:
                    continue
                if isinstance(obj.get("timings"), dict):
                    if obj["timings"].get("predicted_per_second"):
                        reported_tps = float(obj["timings"]["predicted_per_second"])
                    if obj["timings"].get("prompt_ms") and first_tok_t is None:
                        first_tok_t = t0 + (float(obj["timings"]["prompt_ms"]) / 1000.0)
                if isinstance(obj.get("usage"), dict) and obj["usage"].get("completion_tokens"):
                    usage_tokens = int(obj["usage"]["completion_tokens"])
                choices = obj.get("choices") or ()
                if not choices:
                    continue
                delta = choices[0].get("delta") or {}
                piece = delta.get("content") or delta.get("reasoning_content") or delta.get("reasoning") or ""
                if piece:
                    if first_tok_t is None:
                        first_tok_t = time.perf_counter()
                    chunks += 1
                    text_parts.append(piece)

    t_end = time.perf_counter()
    total_s = max(t_end - t0, 1e-6)
    ttft_ms = ((first_tok_t or t_end) - t0) * 1000.0
    decode_s = max(t_end - (first_tok_t or t0), 1e-6)
    full_text = "".join(text_parts)
    tokens = usage_tokens or max(chunks, int(len(full_text) / 3.5))
    exact = bool(usage_tokens or reported_tps)
    tps = reported_tps if reported_tps else (tokens / decode_s)
    return {
        "base_url": base_url,
        "model": model,
        "ttft_ms": round(ttft_ms, 1),
        "tps": round(tps, 1),
        "total_s": round(total_s, 2),
        "tokens": tokens,
        "exact": exact,
    }


def render_repos_table(console):
    from rich.table import Table
    tbl = Table(title="İncelenen Yerel Hızlandırma Repoları", border_style=ACCENT)
    tbl.add_column("Motor", style="bold")
    tbl.add_column("GitHub Repo")
    tbl.add_column("Format")
    tbl.add_column("Kurulum")
    tbl.add_column("Ne zaman en hızlı?")
    for r in REPOS:
        inst = "[green]Tek tık[/]" if r["installable"] else "[dim]Manuel[/]"
        tbl.add_row(r["id"], r["repo"], r["format"], inst, r["best_for"])
    console.print(tbl)


def render_benchmark_table(console, left_name: str, left_res: dict, right_name: str, right_res: dict):
    from rich.table import Table
    tbl = Table(title="Aynı Prompt Hız Kıyaslaması", border_style=ACCENT)
    tbl.add_column("Motor", style="bold")
    tbl.add_column("İlk Token (TTFT)", justify="right")
    tbl.add_column("Üretim (tok/s)", justify="right")
    tbl.add_column("Toplam Süre", justify="right")
    tbl.add_column("Token", justify="right")
    for name, res in ((left_name, left_res), (right_name, right_res)):
        pref = "" if res["exact"] else "~"
        tbl.add_row(name, f"{res['ttft_ms']:.0f} ms", f"{pref}{res['tps']:.1f}", f"{res['total_s']:.2f} sn", str(res["tokens"]))
    console.print(tbl)

    if left_res["tps"] > 0 and right_res["tps"] > 0:
        ratio = right_res["tps"] / left_res["tps"]
        if ratio >= 1.02:
            console.print(f"[green]✓ {right_name} %{round((ratio - 1) * 100)} daha hızlı ({ratio:.2f}×)![/]")
        elif ratio <= 0.98:
            inv = left_res["tps"] / right_res["tps"]
            console.print(f"[yellow]{left_name} bu testte %{round((inv - 1) * 100)} daha hızlı ({inv:.2f}×).[/]")
        else:
            console.print("[dim]İki motor bu testte neredeyse aynı hızda.[/]")


def ensure_managed_engine(cfg: dict, console):
    """Config'de yönetilen bir turbo motor (llama.cpp/koboldcpp) varsa ve kapalıysa otomatik başlatır."""
    eng_id = cfg.get("engine_id")
    gguf_str = cfg.get("gguf_path")
    if not eng_id or not gguf_str:
        return None, cfg
    gguf = Path(gguf_str)
    if not gguf.is_file():
        return None, cfg
    state = load_state()
    info = state.get(eng_id)
    if not info or not Path(info.get("binary", "")).is_file():
        return None, cfg
    base_url = str(cfg.get("base_url") or "").rstrip("/")
    # Zaten çalışıyorsa dokunma
    try:
        with _http() as client:
            if client.get(f"{base_url}/models", timeout=1.5).status_code == 200:
                return None, cfg
    except Exception:
        pass
    m = re.search(r":(\d+)", base_url)
    port = int(m.group(1)) if m else 8080
    ctx = int(cfg.get("context_length") or 16000)
    with console.status(f"{eng_id} başlatılıyor ({gguf.name})..."):
        proc, new_url, new_model = start_engine(info, gguf, port=port, ctx=ctx)
    updated = {**cfg, "base_url": new_url, "model": new_model}
    return proc, updated


def interactive_turbo_flow(prompt_fn, console, current_cfg: dict | None = None, lm_studio_url: str = "http://localhost:1234/v1") -> dict | None:
    """Kurulumda veya /hizlandir ile çalışan interaktif motor kurulum + kıyas akışı."""
    hw = detect_hardware()
    gpu_info = f"{hw['gpu']} ({round(hw['vram_mb'] / 1024)} GB VRAM)" if hw.get("gpu") else f"CPU / {hw['os']} {hw['arch']}"
    console.print(f"\n[bold {ACCENT}]Algılanan donanım:[/] {gpu_info}")
    render_repos_table(console)

    state = load_state()
    installed_llama = state.get("llama.cpp")
    if installed_llama and Path(installed_llama.get("binary", "")).is_file():
        ans = prompt_fn(f"\nKurulu llama.cpp ({installed_llama.get('version')}) bulundu. LM Studio ile kıyaslayayım mı? [E/h]: ").strip().lower()
        if ans == "h":
            return None
        engine_info = installed_llama
    else:
        console.print("\n  [bold]1[/] ggml-org/llama.cpp kur (önerilen — tüm GGUF modeller, sıfır GUI yükü)")
        console.print("  [bold]2[/] LostRuins/koboldcpp kur (tek dosyalık kolay sunucu)")
        console.print("  [bold]0[/] Vazgeç")
        pick = prompt_fn("Hangi hızlandırıcı repoyu kurayım? Modelin hızlanacak [1]: ").strip() or "1"
        if pick == "0":
            return None
        engine_info = install_koboldcpp(hw, console) if pick == "2" else install_llama_cpp(hw, console)
        console.print(f"[green]✓[/] Kuruldu: {engine_info['repo']} {engine_info['version']} ({engine_info['variant']})")

    ggufs = discover_gguf_models()
    if not ggufs:
        console.print("[yellow]Yerel .gguf model dosyası bulunamadı.[/] Tam yolunu yazabilirsin (boş bırakırsan kıyas atlanır).")
        manual = prompt_fn("GGUF yolu: ").strip().strip('"')
        if not manual or not Path(manual).is_file():
            return None
        gguf = Path(manual)
    else:
        cur_model = (current_cfg or {}).get("model", "")
        suggested = match_gguf_for_model(cur_model, ggufs)
        default_idx = (ggufs.index(suggested) + 1) if suggested in ggufs else 1
        console.print("\n[bold]Bulunan yerel GGUF modelleri:[/]")
        for i, g in enumerate(ggufs[:20], 1):
            gb = g.stat().st_size / (1024 ** 3)
            mark = " [green](önerilen)[/]" if i == default_idx else ""
            console.print(f"  [bold {ACCENT}]{i:>2}[/]  {g.name} [dim]({gb:.1f} GB)[/]{mark}")
        while True:
            sel = prompt_fn(f"Kıyaslanacak model [{default_idx}]: ").strip() or str(default_idx)
            if sel.isdigit() and 1 <= int(sel) <= len(ggufs):
                gguf = ggufs[int(sel) - 1]
                break
            console.print("[yellow]Geçersiz seçim.[/]")

    # LM Studio canlı mı kontrol et
    lms_model = (current_cfg or {}).get("model") if (current_cfg and "1234" in current_cfg.get("base_url", "")) else None
    lms_alive = False
    try:
        with _http() as client:
            r = client.get(f"{lm_studio_url.rstrip('/')}/models", timeout=2)
            if r.status_code == 200:
                ms = [m["id"] for m in (r.json().get("data") or ()) if isinstance(m, dict) and m.get("id") and "embed" not in m["id"].lower()]
                if ms:
                    lms_alive = True
                    lms_model = lms_model if lms_model in ms else ms[0]
    except Exception:
        pass

    ctx = int((current_cfg or {}).get("context_length") or 16000)
    lms_res = None
    if lms_alive and lms_model:
        console.print(f"\n[dim]1/2 LM Studio test ediliyor ({lms_model})...[/]")
        try:
            with console.status("LM Studio ölçülüyor (aynı prompt)..."):
                lms_res = benchmark_url(lm_studio_url, lms_model)
            pref = "" if lms_res["exact"] else "~"
            console.print(f"  [dim]LM Studio: {pref}{lms_res['tps']:.1f} tok/s | TTFT {lms_res['ttft_ms']:.0f} ms[/]")
            prompt_fn(
                "\nAdil kıyas (ve VRAM çakışmaması) için LM Studio'daki modeli boşaltıp (Eject) Enter'a bas (küçük modelse direkt Enter): "
            )
        except Exception as e:
            console.print(f"[yellow]LM Studio ölçülemedi: {e}[/]")
    else:
        console.print("[dim]LM Studio açık değil — sadece kurulan motor hız testi yapılacak.[/]")

    console.print(f"\n[dim]2/2 {engine_info['id']} başlatılıyor ve test ediliyor ({gguf.name})...[/]")
    proc = None
    try:
        with console.status(f"{engine_info['id']} yükleniyor (büyük modeller biraz sürebilir)..."):
            proc, eng_url, eng_model = start_engine(engine_info, gguf, ctx=ctx)
        with console.status(f"{engine_info['id']} ölçülüyor (aynı prompt)..."):
            eng_res = benchmark_url(eng_url, eng_model)
    except Exception as e:
        console.print(f"[red]{engine_info['id']} testi başarısız:[/] {e}")
        stop_engine(proc)
        return None

    if lms_res:
        render_benchmark_table(console, "LM Studio", lms_res, engine_info["id"], eng_res)
    else:
        pref = "" if eng_res["exact"] else "~"
        console.print(f"[green]✓ {engine_info['id']}:[/] {pref}{eng_res['tps']:.1f} tok/s | TTFT {eng_res['ttft_ms']:.0f} ms | {eng_res['total_s']:.2f} sn")

    use_it = prompt_fn(f"\nKalfa'yı {engine_info['id']} ({eng_url}) motoruna geçireyim mi? [E/h]: ").strip().lower()
    if use_it == "h":
        stop_engine(proc)
        return None

    # Çalışan süreci kayıt altına al (kalfa açıkken kullanılabilsin)
    return {
        "provider": f"{engine_info['id']} ({engine_info['variant']})",
        "base_url": eng_url,
        "api_key": "",
        "model": eng_model,
        "context_length": ctx,
        "test_cmd": (current_cfg or {}).get("test_cmd", ""),
        "engine_id": engine_info["id"],
        "gguf_path": str(gguf),
        "_proc": proc,
    }

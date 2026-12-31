# Changelog

All notable changes to **kalfa** are documented here.

## [1.2.0] — 2027-01-01
- **`/map`**: Compact token-budgeted repository symbol map built from cached `outline_source`.
- **`git_log` tool & `/commit [msg]`**: Compact one-line commit history tool plus interactive AI commit message generation and approval.
- **`/stats` & live `tok/s` toolbar badge**: Tracks turns, tool calls, generated tokens, average/last `tok/s`, and context utilization.
- **`/export [file.md]`**: Export clean readable conversation logs to Markdown.
- **`/checkpoint [name]` / `/rollback [name]`**: Non-destructive restore bookmarks (`git stash create` inside git repos, undo-stack markers otherwise).
- **`/rewind`**: Drop the last user turn cleanly from conversation history.
- **Piped stdin & `--json` mode**: Pipe outputs directly (`git diff | kalfa "review this"`) and emit machine-readable JSON in headless mode.
- **Tests**: **70 passing tests**.

## [1.1.0] — 2027-01-01
- **Deep performance optimization pass** across startup, file scanning, search, outline, and web compression (zero feature loss):
  - Lazy stdlib imports (`argparse`, `difflib`, `datetime`, `fnmatch`, `shutil`, `subprocess`) + lazy regex compilation (`_rx()`) + fast `-v`/`--version` path: `import kalfa` **29.2 ms → ~16 ms** (~43× faster than v0.3.0's 670 ms), cold CLI `--version` **93.9 ms → ~72 ms**.
  - Stat-keyed `(mtime_ns, size)` caches for `outline_file`, file text + cached lowercase search (`search` **82.7 ms → ~32 ms**), `list_files` (**37.4 ms → ~5.3 ms**), `load_project_instructions`, `ext.py` hooks/skills/commands, and `turbo._probe_llama_flags`.
  - Fast `_fmt_py_args` replacing `ast.unparse`, regex fallback for huge (>160 KB) Python files, and single-`stat()` checks in `read_file`/`outline_file`.
  - String prefix slicing in `os.scandir` instead of per-entry `Path.relative_to().as_posix()`.
  - Hoisted HTML parser class, conditional `<script>/<style>/<svg>` pre-strip, precompiled `_WANTS_NUM_RE`, O(n) chunking, and allocation-free number counting in `web.py` (`compress_text` **85.5 ms → ~14.6 ms**, **5.9× faster**).
- **Tests**: **62 passing tests** (added cache invalidation & HTML fast-strip tests).

## [1.0.0] — 2027-01-01
- **Upgraded `delegate` subagent**: Supports both `research` (parallel-safe) and `edit` modes, configurable `max_steps` (1–30), and optional `model` override.
- **Interactive `/plan` approval flow**: Approve (`e`), cancel (`h`), or refine with notes (`d`) right after plan generation.
- **Auto 1M context detection & Anthropic prompt caching**: Automatically sets `1_000_000` context for 1M cloud models and adds `cache_control: {"type": "ephemeral"}` for Claude system prompts and tool schemas.
- **Editor integration (`/open <file[:line]>`) & diff stats**: Opens files in VS Code / Cursor / OS editor and prints `+added / -removed` diff summaries.
- **Documentation**: Added `docs/MCP.md` and `docs/ARCHITECTURE.md`.
- **Tests**: Expanded to **60 passing tests** across Ubuntu / macOS / Windows CI matrix.

## [0.9.0] — 2027-01-01
- **Native Anthropic Claude API**: Direct Messages API streaming (`x-api-key`, `anthropic-version: 2023-06-01`, `tool_use` / `tool_result` translation, `200000` default context).
- **Subagent (`delegate`)**: Isolated read-only child loop (max 10 steps) returning only a compact summary to keep parent context lean.
- **Hooks (`ext.py`)**: `.kalfa/hooks.json` & `~/.kalfa/hooks.json` supporting `pre_tool` (blocking), `post_tool`, `post_edit`, `on_stop` + `/hooks` command.
- **Skills & custom commands**: On-demand `.kalfa/skills/*/SKILL.md` (`load_skill` tool) and `.kalfa/commands/*.md` (`$ARGUMENTS` expansion) + `/skills` command.
- **`CLAUDE.md` compatibility**: Automatically loaded alongside `KALFA.md` and `AGENTS.md`.
- **One-command MCP presets**: `/mcp add <preset>` (`filesystem`, `memory`, `fetch`, `git`, `github`, `sqlite`).
- **Cross-platform encoding fix**: Reconfigure stdout/stderr to UTF-8 in `main()` (fixes `kalfa --help` on `cp1252` Windows locales caught by CI).
- **Expanded test suite**: 37 → **52 passing tests**.

## [0.8.0] — 2027-01-01
- **Stdio MCP client (`mcp_client.py`)**: Zero-dependency support for `mcpServers` via `~/.kalfa/mcp.json` or `.kalfa/mcp.json` with `/mcp` status/reload command.
- **Atomic `multi_edit` tool**: Apply edits across one or multiple files in a single user-approved diff and rollbackable undo step.
- **Cloud presets & larger contexts**: Added Google Gemini (OpenAI-compatible) preset and raised OpenAI/OpenRouter/Gemini default context allowance.
- **Cross-platform CI & packaging**: GitHub Actions test matrix (`ubuntu-latest`, `macos-latest`, `windows-latest` × Python 3.10/3.11/3.12), MIT `LICENSE`, clean OS-agnostic `README.md` (zero personal paths).

## [0.7.1] — 2026-12-31
- Auto-start managed `llama.cpp` / `koboldcpp` engine on launch (`ensure_managed_engine`).
- Count `reasoning_content` tokens and `timings.prompt_ms` in benchmark TTFT.
- Round VRAM display (`8 GB VRAM` instead of `7 GB`).

## [0.7.0] — 2026-12-31
- Added `turbo.py`: one-click installer for `ggml-org/llama.cpp` and `LostRuins/koboldcpp` plus side-by-side LM Studio benchmark (`/hizlandir`, `/turbo`, `/bench`).
- Measured on RTX 4060 8 GB with `Qwen4-35B-A3B-Q4_K_M.gguf`: `11.5 → 29.8 tok/s` (**2.59×** faster).

## [0.6.0] — 2026-12-31
- Added `outline_file` (Python `ast` + regex), directory-grouped `list_files` / `search`, `compress_shell_output`, parallel read-only tool execution, and persistent disk cache.

## [0.5.0] — 2026-12-31
- Added query-aware web page compression (`web.compress_text`) reducing `/arastir` payloads by ~94%.

## [0.4.2] — 2026-12-31
- Fixed HTTP 403 `User-Agent` rejections and added fallback URL fetching in `fetch_many`.

## [0.4.1] — 2026-12-31
- Added inline Qwen XML/JSON `<tool_call>` recovery and disabled redundant tool calls during `/arastir` summarization.

## [0.4.0] — 2026-12-31
- Lazy imports (`import kalfa` ~670 ms → ~28 ms), keep-alive HTTP pooling, `os.scandir` file cache, and tighter code.

## [0.3.0] — 2026-12-31
- Initial GitHub release with bug fixes, keyless parallel web research, `KALFA.md`, `/plan`, `/compact`, sessions, multi-step `/undo`, `.gitignore`, and headless CLI flags.

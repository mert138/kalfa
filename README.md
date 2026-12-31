# kalfa

[![CI](https://github.com/mert138/kalfa/actions/workflows/ci.yml/badge.svg)](https://github.com/mert138/kalfa/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-ff9f43.svg)](LICENSE)

Hızlı, kompakt, çapraz platform (**Windows / macOS / Linux**) terminal kodlama ajanı.  
Yerel modeller (**LM Studio**, **Ollama**, **`llama.cpp`**, **`koboldcpp`**) ve bulut API'ler (**Anthropic Claude**, **OpenAI**, **OpenRouter**, **Google Gemini**, herhangi bir OpenAI-uyumlu uç nokta) ile çalışır. Harici arama API anahtarı **istemez**.

## Neden kalfa?
- **Çok hızlı açılış:** Lazy import + lazy regex sayesinde `import kalfa` **~16 ms**, soğuk CLI **`--version` ~72 ms** (ilk sürüme göre ~43× hızlı import).
- **Az token, yüksek hız:**
  - `outline_file` (Python `ast` + regex iskelet), dizin/dosya gruplamalı `list_files` / `search`,
  - `compress_shell_output` (test/build loglarında ANSI temizliği ve hata odaklama),
  - Sorgu odaklı web sıkıştırma (**~%94 daha küçük** sayfa çıktısı),
  - Paralel salt-okunur araç çalıştırma ve kalıcı disk önbelleği (`~/.kalfa/cache/`).
- **Gerçek kodlama ajanı:** Dosya okuma/yazma, atomik çok dosyalı `multi_edit`, `edit_file`, `glob_files`, `search` (`rg` varsa onu kullanır), `git_status` / `git_diff`, `run_command`, otomatik test-düzeltme döngüsü (`/test auto`), `+X/-Y` satır özetli `/diff`, çok adımlı `/undo`, onaylı etkileşimli `/plan` (`e`/`h`/`d`), `/open <dosya[:satır]>` IDE entegrasyonu ve araştırma/düzenleme destekli alt ajan (`delegate`).
- **Geniş bağlam & prompt cache:** `gemini-2.5/3`, `gpt-4.1`, `claude-sonnet-4` / `claude-opus-4` modellerinde otomatik **1M token** sınırı + Anthropic `ephemeral` prompt caching.
- **Genişletilebilirlik (`CLAUDE.md` / `KALFA.md` / `AGENTS.md`, Hooks, Skills, MCP):**
  - `CLAUDE.md`, `KALFA.md` ve `AGENTS.md` otomatik yüklenir.
  - **Hooks** (`.kalfa/hooks.json`): `pre_tool` (engelleme destekli), `post_tool`, `post_edit`, `on_stop`.
  - **Skills & özel komutlar**: `.kalfa/skills/*/SKILL.md` (ihtiyaç anında `load_skill` ile yüklenir) ve `.kalfa/commands/*.md` (`$ARGUMENTS` destekli).
  - **MCP ekosistemi**: Sıfır ek bağımlılıklı stdio MCP istemcisi + `/mcp add <şablon>` (`filesystem`, `memory`, `fetch`, `git`, `github`, `sqlite`).
- **Yerel motor hızlandırma (`/hizlandir`):** Kurulumda veya istediğin zaman `ggml-org/llama.cpp` / `LostRuins/koboldcpp` kurar ve **LM Studio ile aynı promptta** canlı hız kıyaslaması yapar.

> **Gerçek ölçüm (RTX 4060 8 GB, `Qwen4-35B-A3B-Q4_K_M.gguf`, 160 token):**  
> LM Studio: `11.5 tok/s` (`13.87 sn`) → `llama.cpp b13876 (CUDA 13.5)`: **`29.8 tok/s` (`7.23 sn`, 2.59× daha hızlı)**.

## Kurulum (Windows / macOS / Linux)

Python **3.10+** gerekir.

```bash
pip install git+https://github.com/mert138/kalfa.git
```

veya kaynaktan:

```bash
git clone https://github.com/mert138/kalfa.git
cd kalfa
pip install .
```

Ardından çalışacağın proje klasöründe:

```bash
kalfa
```

## MCP Yapılandırması

`~/.kalfa/mcp.json` veya proje içinde `.kalfa/mcp.json`:

```json
{
  "mcpServers": {
    "filesystem": {
      "command": "npx",
      "args": ["-y", "@modelcontextprotocol/server-filesystem", "."]
    }
  }
}
```

Oturum içinde `/mcp` ile durumu gör, `/mcp reload` ile yeniden bağlan.

## Komutlar

| Komut | Açıklama |
| --- | --- |
| `/arastir <konu>` | API anahtarsız web araması + paralel sayfa okuma + ~%94 sıkıştırma |
| `/plan <görev>` | Salt okunur kod analizi ve adım adım plan |
| `/hizlandir` | `llama.cpp` / `koboldcpp` kur & LM Studio ile aynı promptta kıyasla |
| `/mcp [add <ad>\|reload]` | MCP sunucularını listele, hazır şablondan ekle (`filesystem`, `git`, `fetch`, `memory`, `sqlite`, `github`) veya yenile |
| `/hooks` | Aktif hook kurallarını listele (`.kalfa/hooks.json`) |
| `/skills` | Skills ve özel slash komutlarını listele (`.kalfa/skills/`, `.kalfa/commands/`) |
| `/map` | Projenin kompakt sınıf/fonksiyon haritasını çıkar |
| `/commit [mesaj]` | AI commit mesajı üretip onaylı commit at |
| `/stats` | Tur, araç sayısı, `tok/s` hız ve bağlam istatistikleri |
| `/export [dosya.md]` | Sohbeti temiz Markdown dosyasına aktar |
| `/checkpoint [ad]` / `/rollback [ad]` | Güvenli geri dönüş noktası kaydet / geri yükle |
| `/rewind` | Son kullanıcı turunu sohbet geçmişinden çıkar |
| `/open <dosya[:satır]>` | Dosyayı VS Code / Cursor / sistem editöründe aç |
| `/init` | Projeyi tarayıp `KALFA.md` kural dosyası oluştur |
| `/model [ad]` | Aynı sunucuda hızlı model değiştir |
| `/setup` | Sağlayıcı ve model ayarlarını yeniden kur |
| `/test [komut\|auto]` | Test komutunu ayarla (`auto` otomatik algılar) |
| `/diff` / `/undo` | Değişiklikleri görüntüle / çok adımlı geri al |
| `/compact` / `/context` / `/ctx <n>` | Context özetle, token kullanımını gör, sınır ayarla |
| `/save [ad]` / `/load <ad>` / `/sessions` | Oturum kaydet / yükle / listele |
| `/izin` / `/clear` / `/help` / `/exit` | İzin durumu, sıfırlama, yardım, çıkış |

Kısayollar: `@dosya.py` (Tab tamamlamalı dosya ekleme) · `!komut` (direkt shell) · `git diff | kalfa "incele"` (piped stdin) · `kalfa --json "görev"` (`--cwd`, `--model`, `--ctx`, `--yes`, `--version`).

## Güvenlik Notları
- Komutlar bilgisayarında çalışır; "soru sorma" (`s`) modunda bile tehlikeli komutlar, silme işlemleri ve hassas dosyalar (`.env`, `.pem`, `.key`) her zaman onay ister.
- Sohbete web içeriği girdiğinde otomatik onay askıya alınır; SSRF korumasıyla yerel ağ adresleri engellenir.
- `/undo` yalnızca Kalfa'nın dosya araçlarının (ve `multi_edit`'in) yaptığı değişiklikleri geri alır, `run_command` etkilerini geri almaz.
- API anahtarı `~/.kalfa/config.json` içinde düz metin saklanır.

## Geliştirme ve Testler

```bash
pip install . pytest
python -m pytest -v
```

Belgeler: [docs/MCP.md](docs/MCP.md) (MCP, Hooks, Skills rehberi) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [CHANGELOG.md](CHANGELOG.md) · [LICENSE](LICENSE) (MIT).

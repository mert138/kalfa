# Kalfa Mimarisi

Kalfa **sıfır şişkinlik, ~30 ms açılış ve minimum token** prensibiyle 5 küçük modülden oluşur:

| Modül | Sorumluluk |
| --- | --- |
| `kalfa.py` | CLI, ajan döngüsü, OpenAI + native Anthropic Claude streaming, araçlar (`outline_file`, `read_file`, `edit_file`, `multi_edit`, `delegate`, `git_*`), `/plan` onay akışı, oturumlar |
| `web.py` | API anahtarsız web araması (`ddgs`), SSRF korumalı paralel okuma, LRU + disk önbelleği, sorgu odaklı **~%94 sıkıştırma** |
| `turbo.py` | Donanım algılama, `llama.cpp` / `koboldcpp` tek tık kurulum, aynı-prompt LM Studio kıyaslaması, otomatik başlatma |
| `mcp_client.py` | Sıfır ek bağımlılıklı stdio JSON-RPC 2.0 MCP istemcisi |
| `ext.py` | Hooks (`pre_tool`/`post_tool`/`post_edit`/`on_stop`), Skills (`SKILL.md`), özel slash komutları ve MCP şablonları |

## Token Tasarruf Stratejisi
1. **Keşif:** `outline_file` (`ast` + regex) → ardından `read_file` ile yalnızca gerekli `start`/`end` satırları.
2. **Dizin/arama sıkıştırma:** `list_files` ve `search` çıktıları dizin/dosya bazında gruplanır.
3. **Web sıkıştırma:** `web.compress_text()` gürültüyü atıp anahtar kelime + sayı yoğunluğuna göre en ilgili paragrafları tutar.
4. **Log sıkıştırma:** `compress_shell_output()` ANSI kodlarını temizler ve hata satırlarını öne çeker.
5. **Alt ajan (`delegate`):** Büyük keşifler veya odaklı düzenlemeler izole bağlamda çalışır, ana bağlama yalnızca kısa özet döner.
6. **Anthropic Prompt Caching:** Sistem promptu ve araç tanımları `ephemeral` önbellekle işaretlenir.
7. **Otomatik budama & `/compact`:** Context %82'yi aşarsa eski büyük araç çıktıları güvenle kısaltılır.

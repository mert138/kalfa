# kalfa
Yerel modeller (LM Studio, Ollama) için sıfır kurulumlu terminal kodlama ajanı. OpenAI / OpenRouter uyumlu API'lerle de çalışır.

Harici arama API anahtarı **istemez**; her bilgisayarda (`pip install .`) çalışır. `ripgrep` (`rg`) ve `git` kuruluysa otomatik hızlandırır, yoksa saf Python ile devam eder.

## Kurulum
1. Python 3.10+ kurulu olsun.
2. kalfa klasöründe `pip install .` (web araştırması dahil her şey kurulur).
3. LM Studio'da Developer sekmesinden sunucuyu başlat (ya da Ollama açık olsun).
4. Çalışacağın proje klasöründe `kalfa` yaz.

Araç kullanabilen (tool calling) bir model seç. Yerel modellerde context uzunluğunu en az `16000` yap.

## Öne Çıkan Özellikler
- **API anahtarsız, sıkıştırılmış web araştırması**: `/arastir <konu>` arama yapar, 3 başarılı sayfayı paralel okur, sorguya en ilgili bölümleri seçip gürültüyü atarak modele çok daha az token ile verir (oranı ekranda gösterir).
- **Proje hafızası**: Proje kökündeki `KALFA.md` / `AGENTS.md` ve `~/.kalfa/KALFA.md` otomatik yüklenir (`/init` ile oluşturabilirsin).
- **Akıllı kod araçları**: `outline_file` (Python `ast` + regex iskelet), satır numaralı `read_file` (`start`/`end`), `glob_files`, dizin/dosya gruplamalı `list_files` ve `search` (`rg` varsa onu kullanır), yakın eşleşme ipuçlu `edit_file`, `git_status`, `git_diff`, `todo_write`.
- **Ultra hızlı çalışma**: Tembel (lazy) importlar, keep-alive HTTP havuzu, paralel salt-okunur araç çalıştırma, `compress_shell_output` (test/build hata sıkıştırma) ve kalıcı disk önbelleği (`~/.kalfa/cache/`).
- **Context yönetimi**: Alt çubukta canlı token tahmini, otomatik eski çıktı kısaltma, `/compact` ile özetleme ve `/ctx <sayı>`.
- **Güvenlik**: `.gitignore` uyumu, hassas dosya koruması (`.env`, `.pem`, `.key`), tehlikeli komut engeli/zorunlu onayı, SSRF korumalı `web_fetch` ve web içeriği sonrası otomatik onay sıfırlama.
- **Çoklu `/undo` ve `/diff`**: Dosya ve boş klasör değişiklikleri için çok adımlı geri alma.
- **Oturum yönetimi**: `/save [ad]`, `/load <ad>`, `/sessions`.
- **Yerel model hızlandırma & kıyas (`/hizlandir`)**: Kurulumda veya istediğin zaman `ggml-org/llama.cpp` / `LostRuins/koboldcpp` kurar, yerel `.gguf` modellerini otomatik bulur ve LM Studio ile **aynı promptta** (TTFT, tok/s, toplam süre) canlı kıyas yapar. Seçilen motor sonraki `kalfa` açılışlarında otomatik başlatılır.
  - *Gerçek ölçüm (RTX 4060 8 GB, `Qwen4-35B-A3B-Q4_K_M.gguf`):* LM Studio **11.5 tok/s** (13.87 sn) → `llama.cpp b13876 (CUDA 13.5)` **29.8 tok/s** (7.23 sn) — **2.59× daha hızlı!**
- **Kısayollar**: `@dosya.py` (prompta dosya ekle, Tab ile tamamla) ve `!komut` (model harcamadan direkt komut çalıştır).
- **Tek seferlik (headless) mod**: `kalfa "README dosyasını özetle"` veya `kalfa --cwd . --yes "..."`.

## Komutlar
`/arastir <konu>` `/plan <görev>` `/hizlandir` `/init` `/model [ad]` `/setup` `/test [komut|auto]` `/diff` `/undo` `/compact` `/context` `/ctx <sayı>` `/save [ad]` `/load <ad>` `/sessions` `/izin` `/clear` `/help` `/exit`

## Dikkat
- Komutlar senin bilgisayarında çalışır. Onaylamadan önce oku. "soru sorma" (`s`) seçsen bile tehlikeli komutlar, silme işlemleri ve hassas dosyalar her zaman onay ister.
- `/undo` sadece kalfa'nın dosya araçlarıyla yaptığı değişiklikleri geri alır, `run_command` etkilerini geri almaz.
- API anahtarı `~/.kalfa/config.json` içinde düz metin durur.
- Web araması anahtarsızdır (`ddgs`). Ücretsiz olduğu için bazen hız sınırına takılabilir.
- Sohbete web içeriği girince "soru sorma" modu askıya alınır; `/clear` ile sıfırlanır.

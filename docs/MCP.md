# Kalfa MCP, Hooks ve Skills Rehberi

## 1. MCP (Model Context Protocol)

Kalfa, sıfır ek bağımlılıkla **stdio JSON-RPC 2.0** tabanlı MCP sunucularına bağlanır. Yapılandırma iki yerden okunur:
- Global: `~/.kalfa/mcp.json`
- Proje: `.kalfa/mcp.json` (aynı isimli sunucu varsa global olanı ezer)

### Tek komutla hazır sunucu ekleme
Oturum içinde:
```
/mcp add filesystem
/mcp add git
/mcp add fetch
/mcp add memory
/mcp add sqlite
/mcp add github
```
Durum ve araç sayısı için `/mcp`, yeniden bağlanmak için `/mcp reload`.

### Elle yapılandırma (`mcpServers` standardı)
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
MCP araçları modele `mcp__<sunucu>__<araç>` adıyla sunulur ve Kalfa kapanırken süreçler temiz sonlandırılır.

---

## 2. Hooks (`.kalfa/hooks.json` / `~/.kalfa/hooks.json`)

Desteklenen olaylar: `pre_tool`, `post_tool`, `post_edit`, `on_stop`.
- `pre_tool` sıfır dışı kodla çıkarsa araç engellenir ve hata mesajı modele iletilir.
- Hook komutlarına `KALFA_EVENT`, `KALFA_TOOL`, `KALFA_PATH` ortam değişkenleri ve stdin'den JSON yükü gönderilir.

```json
{
  "post_edit": [
    { "command": "ruff check --fix $KALFA_PATH", "match": "edit_file|write_file|multi_edit" }
  ],
  "on_stop": [
    { "command": "pytest -q" }
  ]
}
```

---

## 3. Skills ve Özel Slash Komutları

- **Skill**: `.kalfa/skills/<ad>/SKILL.md`  
  Sistem promptuna yalnızca kısa indeks eklenir; model ihtiyaç duyduğunda `load_skill` aracıyla tam metni okur.
- **Özel slash komutu**: `.kalfa/commands/<ad>.md`  
  Oturum içinde `/<ad> argüman` olarak çalışır (`$ARGUMENTS` yer tutucusunu destekler).

Mevcut skill ve komutları görmek için `/skills`.

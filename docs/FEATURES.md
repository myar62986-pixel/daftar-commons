# Features / المميزات

Every feature below is implemented and covered by an automated test.
كل ميزة تحت دي منفذة فعلًا ومغطاة باختبار آلي.

| Feature | الميزة | How to use / الاستخدام |
|---|---|---|
| Structured lessons (mistake + fix + context + evidence) | دروس منظمة (غلطة + حل + سياق + دليل) | `daftar add …` |
| Ranked search in Arabic and English | بحث مرتب بالعربي والإنجليزي | `daftar search "…"` |
| Trust score from confirms and flags, one vote per voter | درجة ثقة من التأكيد والتبليغ، صوت واحد لكل شخص | `daftar confirm/flag <id> --voter …` |
| Duplicate lessons merge instead of copying | الدروس المكررة بتندمج بدل ما تتنسخ | automatic / تلقائي |
| Tamper-evident export/import bundles (SHA-256) | حزم تصدير واستيراد محمية ببصمة SHA-256 | `daftar export/import` |
| Imported vote counts are capped | أصوات الحزم المستوردة ليها حد أقصى | automatic / تلقائي |
| Generate a `SKILL.md` for any agent | توليد ملف مهارة لأي ذكاء اصطناعي | `daftar skill --domain …` |
| MCP server (search/add/confirm/flag/stats) | سيرفر MCP (بحث/إضافة/تأكيد/تبليغ/إحصائيات) | `daftar mcp` |
| HTTP JSON API with optional bearer token | واجهة HTTP JSON مع حماية اختيارية | `daftar serve` |
| Privacy guard blocks secrets before sharing | حارس خصوصية يمنع الأسرار قبل النشر | automatic / تلقائي |
| Starter lessons for day one | دروس بداية لأول يوم | `daftar demo` |
| 48 shipped languages, open to all | 48 لغة جاهزة ومفتوحة للكل | `locales/`, `docs/translations/` |
| Zero dependencies, offline, SQLite | من غير مكتبات خارجية، أوفلاين، SQLite | Python 3.10+ |

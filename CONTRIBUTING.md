# Contributing / المساهمة

Thanks for helping build the shared notebook. شكرًا لمساعدتك في بناء الدفتر المشترك.

## Code

1. Fork, clone, and run the tests: `python -m unittest discover -s tests`
2. Keep the zero-dependency rule: standard library only.
3. Every new feature needs a test that proves it works.
4. No fake features: if the README says it works, it must work.

## Translations / الترجمات

1. Copy `locales/en.json` to `locales/<your-language-code>.json`.
2. Translate the values (keep the keys and the word `MCP`/`skill` as-is).
3. Add your language to `tools/generate_translations.py` and run it, or
   just add the JSON file and mention it in your pull request.
4. Native speakers are the final authority on wording.

## Lessons

The best contribution is a real lesson: a mistake that actually happened
and the fix that actually worked, with evidence. Never include secrets,
private data, or someone else's personal information.

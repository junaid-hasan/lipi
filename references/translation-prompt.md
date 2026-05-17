# Translation Prompt Strategy

## Bbox-aware translation

The translation pipeline extracts bbox references (`![image](image_N.png)`) from the source text before sending to the translation model. The text segments between bboxes are joined with `---` separators. After translation, the `---` separators are used to split the translated text back into segments, and the original bbox references are re-interleaved at their correct positions.

This ensures that:
- Bbox annotations are never sent to the translation model (they're not natural language)
- Bbox references survive translation at their original positions
- The translation model only sees the text it needs to translate

## Language-agnostic prompt

The translation prompt is intentionally language-agnostic — it does not mention the source language by name. This works because:
1. The translation model (Qwen3.5-2B) is multilingual and can detect the source language
2. The prompt says "Translate the following text to English" without specifying the source
3. This avoids prompt engineering per language pair

## Structural constraints

The prompt explicitly instructs the model to preserve:
- **Math notation**: `$...$` (inline) and `$$...$$` (display) — must be copied verbatim
- **HTML tables**: `<table>`, `<tr>`, `<td>`, `<th>` — must maintain proper nesting and count
- **Separators**: `---` between text segments — must be preserved exactly
- **Markup**: No modification of any structural markup

## Escalating retry prompts

After structural validation fails, the translation is retried with escalating prompt strictness:

| Attempt | Prompt level | Added constraint |
|---|---|---|
| 1 (initial) | `default` | Standard translation rules |
| 2 | `retry_1` | "Ensure structural integrity." |
| 3 | `retry_2` | "CRITICAL: Do NOT modify any math ($, $$), HTML tags, or separators (---)." |
| 4 | `retry_3` | "WARNING: The previous translation corrupted document structure. Preserve ALL markup exactly." |

After 4 attempts (1 initial + 3 retries), the page is flagged as failed and the best-effort translation is used.

## Prompt files

Prompts are stored in `prompts/translation.json` and can be edited independently. The `translate.py` script reads from this file.

## Parent PRD

`issues/prd-pypdfium2.md`

## What to build

Replace `pdftoppm` subprocess calls with `pypdfium2` for single-page sequential rendering. This is the core engine swap — no parallelism changes yet, just get the sequential path working end-to-end with pypdfium2.

Replace `_render_pages()` to use `pypdfium2.PdfDocument` to open the PDF, iterate pages in range, call `page.render(scale=dpi/72)` to get a bitmap, and save as PNG (or JPEG via PIL `.save()`). Drop the `pdftoppm` subprocess call, the temp-file prefix scheme, and the file-rename step — pypdfium2 renders directly to the final filename.

Replace `_get_page_count()` to use `len(PdfDocument(pdf_path))` instead of `pdfinfo`. Remove the `_count_pages_by_trial()` fallback entirely.

Replace `_PDFTOPPM_EXT` and `_extract_page_number()` — these are pdftoppm-specific helpers with no pypdfium2 equivalent.

Keep `_resolve_pdf()` and URL download support unchanged.

## Acceptance criteria

- [ ] `convert_pdf_to_images(pdf, out_dir, dpi=200, first_page=1, last_page=3)` produces 3 correctly-named PNG files
- [ ] Output images have correct pixel dimensions for target DPI (e.g., 8.5"×11" page at 200 DPI = 1700×2200 pixels)
- [ ] JPEG output works via `fmt="jpeg"`
- [ ] Page count from `len(PdfDocument())` matches `pdfinfo` on fixture PDFs
- [ ] URL download still works — `convert_pdf_to_images("http://...", out_dir)` downloads and renders
- [ ] No `pdftoppm`, `pdfinfo`, or any poppler binary is invoked
- [ ] Public API signature unchanged

## Blocked by

None — can start immediately.

## User stories addressed

- User story 1: Windows user — `pip install` is enough
- User story 2: macOS Apple Silicon — works out of the box
- User story 3: Linux user — no system packages needed
- User story 6: URL download pipeline works identically
- User story 7: Output quality matches at high DPI

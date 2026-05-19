## Parent PRD

`issues/prd-pypdfium2.md`

## What to build

Update the test suite and documentation to reflect the pypdfium2 migration.

**Tests:** Remove the `_require_pdftoppm()` guard — all tests run unconditionally. Add a pypdfium2-specific test that verifies `len(PdfDocument(fixture_pdf))` matches the known page counts (gallileo_la = 68, delmonte_it = 280). Add a test verifying output image pixel dimensions at 200 DPI match expected values for US-letter or A4 pages. The existing test assertions (filename patterns, page count, URL download, CLI flags, `_split_page_range`) remain identical — only the render engine changed underneath.

The `_split_page_range` tests stay (the function is replaced in 002 but its tests are independent unit tests that verify the chunking algorithm). After 002, these tests can be removed or repurposed if the function no longer exists.

**Dependencies:** Add `pypdfium2>=4.0.0` to `requirements.txt`. No entries are removed (poppler was never listed).

**Documentation:** In `SKILL.md`, replace `pdftoppm (poppler-utils)` in the dependencies table with `pypdfium2` and note it installs via `pip`. Add pypdfium2 to the pip packages list. Remove the `apt install poppler-utils` / `brew install poppler` instructions from the setup procedure. Update the platform compatibility notes if they mention poppler.

## Acceptance criteria

- [ ] All `test_pdf_to_images.py` tests pass without `pdftoppm` installed on the system
- [ ] `_require_pdftoppm()` no longer exists in the test file
- [ ] Test verifies page count from pypdfium2 matches fixture metadata
- [ ] Test verifies output image dimensions at 200 DPI
- [ ] `requirements.txt` includes `pypdfium2>=4.0.0`
- [ ] `SKILL.md` dependencies table lists pypdfium2 instead of poppler
- [ ] `SKILL.md` setup procedure no longer references `apt` or `brew` for PDF rendering
- [ ] No mention of `pdftoppm` or `poppler` remains in any documentation file

## Blocked by

- Blocked by `issues/002-threadpool-parallel-render.md`

## User stories addressed

- User story 5: Developer CI — tests pass with `pip install` only

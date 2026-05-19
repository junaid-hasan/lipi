# PRD: Migrate PDF rendering from pdftoppm to pypdfium2

## Problem Statement

lipi currently depends on `pdftoppm` (poppler-utils) as a system binary for converting PDF pages to images. This is the last remaining system dependency that cannot be installed via `pip`. On Windows, installing poppler is especially painful (requires chocolatey or manual prebuilt downloads). On macOS, it requires Homebrew. This adds friction to the "clone and run" experience and prevents a pure `pip install -r requirements.txt` setup across all platforms.

Additionally, `pdfinfo` (also from poppler) is used for page counting with a fragile trial-and-error fallback.

## Solution

Replace `pdftoppm` + `pdfinfo` with `pypdfium2`, a BSD-3-Clause licensed Python wrapper around PDFium (Chromium's PDF engine). PDFium renders pages as bitmaps with identical quality to Chrome's built-in PDF viewer. pypdfium2 is a pure `pip install` package — no system deps, works identically on Linux, macOS, and Windows (x86-64 and ARM).

The migration preserves the existing `convert_pdf_to_images()` public API exactly. All callers (`run_ocr.py`, `run_translate.py`) continue to work without changes. The 0.75× CPU core parallelism is maintained but switched from subprocess-based parallelism to `concurrent.futures.ThreadPoolExecutor` (PDFium rendering releases the GIL, so threads are effective).

## User Stories

1. As a Windows user setting up lipi, I want `pip install -r requirements.txt` to install everything I need, so I don't have to hunt down system packages.

2. As a macOS user on Apple Silicon, I want the PDF renderer to work out of the box after `pip install`, so I can run lipi immediately after cloning.

3. As a Linux user with limited disk space, I want to avoid installing both poppler-utils and its dependencies when I already have Python.

4. As a user converting a 500-page PDF, I want parallel page rendering at 0.75× my CPU cores, so the conversion is fast without starving other processes.

5. As a developer running the test suite in CI, I want pdf_to_images tests to pass without installing system packages, so CI setup is a single `pip install` step.

6. As a user downloading a PDF from a URL, I want the URL→images pipeline to continue working identically after the migration.

7. As a user rendering at high DPI (200+), I want identical output quality to the current pdftoppm renderer.

## Implementation Decisions

### Decision 1: Keep the public API unchanged

`convert_pdf_to_images(pdf_input, output_dir, *, dpi, fmt, first_page, last_page) -> list[Path]` stays exactly the same. The internal implementation changes but callers see zero difference.

### Decision 2: Use ThreadPoolExecutor for parallelism

pypdfium2's `page.render()` is a C function that releases the GIL during rendering. `ThreadPoolExecutor` is simpler than subprocess management (no UUID prefixes, no I/O parsing, no subprocess error handling). The 0.75× fraction applies to thread count: `max_workers = floor(os.cpu_count() * 0.75)`.

### Decision 3: Drop pdfinfo entirely

pypdfium2 provides `len(PdfDocument(pdf_path))` for instant page count. The `_count_pages_by_trial` fallback (which renders pages until failure) is removed entirely.

### Decision 4: Handle JPEG output via PIL

pdftoppm supports `-jpeg` natively; pypdfium2 renders to a bitmap. For JPEG output, render to a PIL Image, then `img.save(path, format="JPEG")`.

### Decision 5: License compatibility

pypdfium2 is BSD-3-Clause. lipi can remain Apache-2.0. No copyleft propagation.

### Decision 6: DPI semantics

pdftoppm uses `-r DPI`; pypdfium2 uses `scale = target_dpi / 72.0`. The `dpi` parameter in the public API is unchanged (user specifies target DPI). Internally, `scale = dpi / 72.0` is passed to `page.render()`.

## Testing Decisions

Tests should verify external behavior, not implementation details:

- **Existing tests**: All current `test_pdf_to_images.py` tests must continue to pass with the same assertions. The `_require_pdftoppm()` guard is removed — tests always run.
- **New tests**: Add a test verifying parallel rendering produces the correct number of pages with correct filenames when `cpu_count > 1`.
- **Output quality**: A smoke test compares a known-good page render from pdftoppm against the pypdfium2 render at the same DPI, verifying pixel dimensions match (not pixel values — renderers differ at the subpixel level).
- **Page count**: Test that `len(PdfDocument(pdf))` matches the expected page count from fixture PDFs.
- **Fixture PDFs**: Use the existing test fixture PDFs (`gallileo_la.pdf`, `delmonte_it.pdf`) — no new fixtures needed.

## Out of Scope

- Changing the output directory structure or naming convention
- Adding GPU-accelerated rendering (PDFium is CPU-only)
- Supporting other output formats beyond PNG and JPEG
- Changing the public API signature of `convert_pdf_to_images()`
- Migrating other poppler-dependent code (none exists — pdfinfo was the only other)
- Adding progress bars or callbacks for rendering progress

## Further Notes

- pypdfium2 wheel is ~5MB, installs via standard PyPI. No build tools needed.
- PDFium is maintained by Google as part of Chromium — battle-tested on billions of PDFs.
- The GIL release during rendering means ThreadPoolExecutor scales nearly linearly with core count. On a 4-core machine with 3 workers (0.75×), rendering speed should match or exceed the current subprocess approach since there's no subprocess spawning overhead per chunk.
- The `requirements.txt` gains `pypdfium2>=4.0.0` and drops no entries (poppler was never in requirements.txt).

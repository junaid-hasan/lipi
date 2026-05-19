## Parent PRD

`issues/prd-pypdfium2.md`

## What to build

Replace the subprocess-based parallel rendering path (`_render_pages_parallel`) with `concurrent.futures.ThreadPoolExecutor`. Each worker thread opens the PDF independently (pypdfium2 is thread-safe for reading), renders one page, and saves it.

Drop all the subprocess management code: `_split_page_range()`, UUID-prefix temp files, `subprocess.Popen` dispatch, `communicate()` timeout handling, and the temp-file rename step. pypdfium2 renders directly to the final filename — no post-processing needed.

Keep the `_PARALLEL_CPU_FRACTION = 0.75` constant. Worker count is `max(1, floor(os.cpu_count() * 0.75))`. Single-page PDFs and `cpu_count == 1` fall back to the sequential path (unchanged decision from the current code).

The sequential `_render_pages()` becomes the fallback for few pages or single-core. The parallel path only engages when `num_workers > 1 and page_count > 1`.

## Acceptance criteria

- [ ] 10 pages on a 4-core machine spawns 3 worker threads (0.75×4 = 3)
- [ ] All pages rendered have correct filenames (`page_0001.png` through `page_0010.png`)
- [ ] Single-page PDF uses sequential path regardless of core count
- [ ] `cpu_count == 1` always uses sequential path
- [ ] Rendered images are valid PNGs with correct dimensions
- [ ] No subprocess, no UUID prefixes, no temp file rename logic remains
- [ ] Timeout handling is simpler — `ThreadPoolExecutor` futures with `future.result(timeout=...)`

## Blocked by

- Blocked by `issues/001-core-pypdfium2-swap.md`

## User stories addressed

- User story 4: Fast parallel rendering at 0.75× cores

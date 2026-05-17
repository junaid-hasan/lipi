#!/usr/bin/env node
/**
 * render_html.js — Convert rendered markdown to standalone HTML.
 *
 * Pipeline: remark-parse → remark-gfm → remark-math
 *           → rehype-raw → rehype-katex → rehype-stringify
 *
 * Each page body is processed independently so an unclosed $
 * on one page cannot poison subsequent pages.
 *
 * Usage:
 *   node scripts/render_html.js input.md [--output output.html] [--dark]
 */

import { readFileSync, writeFileSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { unified } from "unified";
import remarkParse from "remark-parse";
import remarkGfm from "remark-gfm";
import remarkMath from "remark-math";
import remarkRehype from "remark-rehype";
import rehypeRaw from "rehype-raw";
import rehypeKatex from "rehype-katex";
import rehypeStringify from "rehype-stringify";

// ---------------------------------------------------------------------------
// Resolve CSS path relative to this script
// ---------------------------------------------------------------------------

const __dirname = fileURLToPath(new URL(".", import.meta.url));
const cssPath = resolve(__dirname, "..", "css", "amsart.css");
const css = readFileSync(cssPath, "utf-8");

// ---------------------------------------------------------------------------
// Parse CLI args
// ---------------------------------------------------------------------------

const args = process.argv.slice(2);
let inputFile = null;
let outputFile = null;
let dark = false;

for (let i = 0; i < args.length; i++) {
  switch (args[i]) {
    case "--output":
    case "-o":
      outputFile = args[++i];
      break;
    case "--dark":
      dark = true;
      break;
    default:
      if (!inputFile) inputFile = args[i];
  }
}

if (!inputFile) {
  console.error("Usage: node scripts/render_html.js input.md [--output output.html] [--dark]");
  process.exit(1);
}

// ---------------------------------------------------------------------------
// Markdown → HTML  (page-by-page, independent)
// ---------------------------------------------------------------------------

const markdown = readFileSync(inputFile, "utf-8");

const processor = unified()
  .use(remarkParse)
  .use(remarkGfm)
  .use(remarkMath)
  .use(remarkRehype, { allowDangerousHtml: true })
  .use(rehypeRaw)
  .use(rehypeKatex, {
    output: "html",
    strict: false,
  })
  .use(rehypeStringify, { allowDangerousHtml: true });

// Split by page label divs and render each body independently.
// Pattern: <div class="page-label">Page N</div>\n\n
const PAGE_DIV_RE = /(<div class="page-label">Page \d+<\/div>\n\n)/g;
const segments = markdown.split(PAGE_DIV_RE);

// segments[0] is preamble (if any). After that: label, body, label, body, ...
const renderedParts = [];

// Render preamble
if (segments[0] && segments[0].trim()) {
  renderedParts.push(String(await processor.process(segments[0])));
}

// Render each page: label (raw HTML) + body (processed markdown)
for (let i = 1; i < segments.length; i += 2) {
  const label = segments[i];          // <div class="page-label">Page N</div>\n\n
  const body = segments[i + 1] || ""; // page body markdown
  const renderedBody = String(await processor.process(body));
  renderedParts.push(label + renderedBody);
}

const bodyContent = renderedParts.join("");

// ---------------------------------------------------------------------------
// Build standalone HTML document
// ---------------------------------------------------------------------------

const darkClass = dark ? ' class="dark"' : "";

const html = `<!DOCTYPE html>
<html lang="en"${darkClass}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OCR Output</title>
<style>
${css}
</style>
</head>
<body>
<div class="paper">
${bodyContent}
</div>
</body>
</html>
`;

if (outputFile) {
  writeFileSync(outputFile, html, "utf-8");
  console.log(`Wrote ${outputFile}`);
} else {
  process.stdout.write(html);
}

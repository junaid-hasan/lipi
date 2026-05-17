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

// ---------------------------------------------------------------------------
// Extract translation footer (issue 034)
// ---------------------------------------------------------------------------

const FOOTER_FENCE_RE = /<!-- translation-footer -->\n([\s\S]*?)\n<!-- \/translation-footer -->/;
const footerMatch = markdown.match(FOOTER_FENCE_RE);
let footerBody = null;
let cleanMarkdown = markdown;

if (footerMatch) {
  footerBody = footerMatch[1].trim();
  // Remove the footer fence block from markdown
  cleanMarkdown = markdown.replace(FOOTER_FENCE_RE, "").trim();
}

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
const segments = cleanMarkdown.split(PAGE_DIV_RE);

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

// Footer div (if extracted from markdown)
const footerHtml = footerBody
  ? `\n<div class="translation-footer"><p>${footerBody}</p></div>\n`
  : "";

// ---------------------------------------------------------------------------
// Build standalone HTML document
// ---------------------------------------------------------------------------

const darkAttr = dark ? ' data-theme="dark"' : "";

// Inline script: runs before paint to avoid theme flash.
// Priority: localStorage > default attribute (from --dark flag) > prefers-color-scheme
const themeScript = `
<script>
(function() {
  var saved = localStorage.getItem('lipi-theme');
  if (saved === 'dark' || saved === 'light') {
    document.documentElement.setAttribute('data-theme', saved);
  } else if (document.documentElement.getAttribute('data-theme') === 'dark') {
    /* --dark flag defaults to dark; keep it */
  } else if (window.matchMedia('(prefers-color-scheme: dark)').matches) {
    document.documentElement.setAttribute('data-theme', 'dark');
  }
})();
</script>`;

// Toggle button and script (at end of body)
const toggleHtml = `
<button id="theme-toggle" title="Toggle light/dark mode" aria-label="Toggle light/dark mode">☀</button>
<script>
(function() {
  var btn = document.getElementById('theme-toggle');
  function updateIcon() {
    var dark = document.documentElement.getAttribute('data-theme') === 'dark';
    btn.textContent = dark ? '☾' : '☀';
  }
  updateIcon();
  btn.addEventListener('click', function() {
    var current = document.documentElement.getAttribute('data-theme');
    var next = current === 'dark' ? 'light' : 'dark';
    document.documentElement.setAttribute('data-theme', next);
    localStorage.setItem('lipi-theme', next);
    updateIcon();
  });
})();
</script>`;

const html = `<!DOCTYPE html>
<html lang="en"${darkAttr}>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>OCR Output</title>
${themeScript}
<style>
${css}
</style>
</head>
<body>
<div class="paper">
${bodyContent}${footerHtml}
</div>
${toggleHtml}
</body>
</html>
`;

if (outputFile) {
  writeFileSync(outputFile, html, "utf-8");
  console.log(`Wrote ${outputFile}`);
} else {
  process.stdout.write(html);
}

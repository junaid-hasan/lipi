/**
 * Tests for render_html.js translation footer detection (issue 034).
 *
 * Usage:
 *   node tests/test_render_html_footer.mjs
 */

import { readFileSync, writeFileSync, unlinkSync } from "node:fs";
import { resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { execSync } from "node:child_process";
import { ok } from "node:assert";

const __dirname = fileURLToPath(new URL(".", import.meta.url));
const scriptPath = resolve(__dirname, "..", "scripts", "render_html.js");
const tmpDir = resolve(__dirname, "..", "tmp");

function getBodyContent(html) {
  const start = html.indexOf('<div class="paper">');
  const end = html.indexOf('</div>', start);
  return html.substring(start, end + 6);
}

// ---------------------------------------------------------------------------
// Test 1: Markdown with footer fence → HTML contains footer div
// ---------------------------------------------------------------------------

{
  const mdPath = resolve(tmpDir, "test_footer.md");
  const htmlPath = resolve(tmpDir, "test_footer.html");

  const markdown = `## page_0001.png
Some text here.

More content.

<!-- translation-footer -->
**Translation:** French → Chinese — verified ✓
<!-- /translation-footer -->`;

  writeFileSync(mdPath, markdown, "utf-8");
  execSync(`node ${scriptPath} ${mdPath} --output ${htmlPath}`, { stdio: "pipe" });

  const html = readFileSync(htmlPath, "utf-8");
  const bodyContent = getBodyContent(html);

  ok(bodyContent.includes('class="translation-footer"'), "HTML should contain translation-footer div");
  ok(html.includes("French → Chinese"), "Footer should contain language pair");
  ok(html.includes("verified ✓"), "Footer should contain verification status");

  // Footer should appear after page content
  const someContentIdx = bodyContent.indexOf("Some text here");
  const footerIdx = bodyContent.indexOf("translation-footer");
  ok(footerIdx > someContentIdx, "Footer should appear after page content");

  // The fence comments should NOT appear in HTML
  ok(!bodyContent.includes("<!-- translation-footer -->"), "HTML should not contain raw fence comment");

  unlinkSync(mdPath);
  unlinkSync(htmlPath);
  console.log("  ✓ Test 1 passed: footer fence → footer div in HTML");
}

// ---------------------------------------------------------------------------
// Test 2: Markdown without footer fence → no footer div in body
// ---------------------------------------------------------------------------

{
  const mdPath = resolve(tmpDir, "test_no_footer.md");
  const htmlPath = resolve(tmpDir, "test_no_footer.html");

  const markdown = `## page_0001.png
Some text here.

More content without any footer fence.`;

  writeFileSync(mdPath, markdown, "utf-8");
  execSync(`node ${scriptPath} ${mdPath} --output ${htmlPath}`, { stdio: "pipe" });

  const html = readFileSync(htmlPath, "utf-8");
  const bodyContent = getBodyContent(html);

  ok(!bodyContent.includes("translation-footer"), "HTML without footer fence should not have footer div");

  unlinkSync(mdPath);
  unlinkSync(htmlPath);
  console.log("  ✓ Test 2 passed: no footer fence → no footer div");
}

// ---------------------------------------------------------------------------
// Test 3: Footer with mismatch variant
// ---------------------------------------------------------------------------

{
  const mdPath = resolve(tmpDir, "test_footer_mismatch.md");
  const htmlPath = resolve(tmpDir, "test_footer_mismatch.html");

  const markdown = `## page_0001.png
Some content.

<!-- translation-footer -->
**Translation:** German → English — ⚠ output detected as French, review needed
<!-- /translation-footer -->`;

  writeFileSync(mdPath, markdown, "utf-8");
  execSync(`node ${scriptPath} ${mdPath} --output ${htmlPath}`, { stdio: "pipe" });

  const html = readFileSync(htmlPath, "utf-8");
  const bodyContent = getBodyContent(html);

  ok(bodyContent.includes('class="translation-footer"'), "HTML should contain footer div");
  ok(html.includes("German → English"), "Footer should contain language pair");
  ok(html.includes("review needed"), "Footer should contain warning");

  unlinkSync(mdPath);
  unlinkSync(htmlPath);
  console.log("  ✓ Test 3 passed: mismatch footer rendered correctly");
}

// ---------------------------------------------------------------------------
// Test 4: Footer with skipped variant
// ---------------------------------------------------------------------------

{
  const mdPath = resolve(tmpDir, "test_footer_skipped.md");
  const htmlPath = resolve(tmpDir, "test_footer_skipped.html");

  const markdown = `## page_0001.png
Some content.

<!-- translation-footer -->
**Translation:** Document is in French — translation skipped
<!-- /translation-footer -->`;

  writeFileSync(mdPath, markdown, "utf-8");
  execSync(`node ${scriptPath} ${mdPath} --output ${htmlPath}`, { stdio: "pipe" });

  const html = readFileSync(htmlPath, "utf-8");
  const bodyContent = getBodyContent(html);

  ok(bodyContent.includes('class="translation-footer"'), "HTML should contain footer div");
  ok(html.includes("translation skipped"), "Footer should contain skip message");

  unlinkSync(mdPath);
  unlinkSync(htmlPath);
  console.log("  ✓ Test 4 passed: skipped footer rendered correctly");
}

console.log("\nAll render_html footer tests passed!");

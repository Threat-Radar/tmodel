// @ts-expect-error Vitest runs this in Node without app-wide Node types.
import { spawnSync } from "node:child_process";
// @ts-expect-error Vitest runs this in Node without app-wide Node types.
import { existsSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
// @ts-expect-error Vitest runs this in Node without app-wide Node types.
import { tmpdir } from "node:os";
// @ts-expect-error Vitest runs this in Node without app-wide Node types.
import { join } from "node:path";
// @ts-expect-error Vitest runs this in Node without app-wide Node types.
import process from "node:process";
// @ts-expect-error Vitest runs this in Node without app-wide Node types.
import { fileURLToPath, pathToFileURL } from "node:url";
import { build } from "vite";
import { expect, it } from "vitest";

const chrome = [
  process.env.CHROME_PATH,
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
  "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
].find((path) => path && existsSync(path));

it.skipIf(!chrome && !process.env.CI)("fits refreshed desktop paths after the review panel reveals them", async () => {
  if (!chrome) throw new Error("Set CHROME_PATH to run the path layout test");
  const dir = mkdtempSync(join(tmpdir(), "tmodel-path-fit-"));
  try {
    await build({
      configFile: false,
      logLevel: "silent",
      build: {
        outDir: dir,
        lib: {
          entry: fileURLToPath(new URL("./path-view.browser.test-support.ts", import.meta.url)),
          name: "PathFitTest",
          formats: ["iife"],
          fileName: () => "path-fit.js",
        },
      },
    });
    const page = join(dir, "index.html");
    writeFileSync(page, '<!doctype html><meta charset="utf-8"><script defer src="path-fit.js"></script>');
    for (const width of [500, 1600]) {
      const result = spawnSync(chrome, [
        "--headless=new", "--disable-gpu", "--no-first-run", "--no-default-browser-check",
        ...(process.platform === "linux" ? ["--no-sandbox"] : []),
        `--user-data-dir=${join(dir, "profile")}`, `--window-size=${width},900`, "--dump-dom",
        pathToFileURL(page).href,
      ], { encoding: "utf8", timeout: 20_000 });
      const json = /<pre id="path-fit-result">(.*?)<\/pre>/u.exec(result.stdout ?? "")?.[1];
      if (!json) throw new Error(`Chrome produced no path measurements at ${width}px: ${result.error ?? result.stderr}`);
      const { hidden, firstReveal, revealed, later, preservedZoom, manualFit, fitWidths } = JSON.parse(json);
      expect(hidden).toBe(true);
      expect(preservedZoom).toBe(true);
      expect(fitWidths, `fits while visible at ${width}px`).toHaveLength(4);
      expect(fitWidths).not.toContain(0);
      for (const box of [firstReveal, revealed, later, manualFit]) {
        expect(box.x2 - box.x1).toBeGreaterThan(100);
        expect(box.y2 - box.y1).toBeGreaterThan(100);
        expect(box.x1, `left edge at ${width}px`).toBeGreaterThanOrEqual(0);
        expect(box.y1, `top edge at ${width}px`).toBeGreaterThanOrEqual(0);
        expect(box.x2, `right edge at ${width}px`).toBeLessThanOrEqual(box.width);
        expect(box.y2, `bottom edge at ${width}px`).toBeLessThanOrEqual(box.height);
      }
    }
  } finally {
    rmSync(dir, { recursive: true, force: true });
  }
}, 60_000);

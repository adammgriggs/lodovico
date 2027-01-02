// Bundle the page-list selection checks and run one case.
import * as esbuild from "esbuild";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const outfile = join(mkdtempSync(join(tmpdir(), "browser-")), "browser.test.mjs");
await esbuild.build({
  entryPoints: [fileURLToPath(new URL("./src/browser.test.ts", import.meta.url))],
  bundle: true,
  format: "esm",
  platform: "node",
  outfile,
  target: "es2022",
  logLevel: "silent",
});
const arg = process.argv.find((a, i) => i >= 2);
process.argv = [process.argv[0], outfile, arg || ""];
await import(pathToFileURL(outfile).href);

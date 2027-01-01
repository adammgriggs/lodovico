// Bundle the unsaved-dialog checks and run one case (the name is argv after --).
import * as esbuild from "esbuild";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const outfile = join(mkdtempSync(join(tmpdir(), "unsaved-")), "unsaved.test.mjs");
await esbuild.build({
  entryPoints: [fileURLToPath(new URL("./src/unsaved.test.ts", import.meta.url))],
  bundle: true,
  format: "esm",
  platform: "node",
  outfile,
  target: "es2022",
  jsx: "automatic",
  jsxImportSource: "preact",
  logLevel: "silent",
});
const arg = process.argv.find((a, i) => i >= 2);
process.argv = [process.argv[0], outfile, arg || ""];
await import(pathToFileURL(outfile).href);

// Bundle the placement-snap checks and run one case (the name is argv after --).
import * as esbuild from "esbuild";
import { mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { fileURLToPath, pathToFileURL } from "node:url";

const outFlag = process.argv.indexOf("--bundle");
const outfile = outFlag >= 0 ? process.argv[outFlag + 1] : join(mkdtempSync(join(tmpdir(), "snap-")), "snap.test.mjs");
await esbuild.build({
  entryPoints: [fileURLToPath(new URL("./src/snap.test.ts", import.meta.url))],
  bundle: true,
  format: "esm",
  platform: "node",
  outfile,
  target: "es2022",
  logLevel: "silent",
});
if (outFlag >= 0) process.exit(0);
const arg = process.argv.find((a, i) => i >= 2 && a !== "--bundle" && process.argv[i - 1] !== "--bundle");
process.argv = [process.argv[0], outfile, arg || ""];
await import(pathToFileURL(outfile).href);

// Builds the Lodovico screens into ../src/lodovico/web/static (committed, so
// installing Lodovico never needs Node). Usage: node build.mjs [--watch]
import * as esbuild from "esbuild";
import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";

const out = "../src/lodovico/web/static";
mkdirSync(out, { recursive: true });
copyFileSync("src/index.html", `${out}/index.html`);
copyFileSync("src/app.css", `${out}/app.css`);
// dockview's ESM build has no stylesheet; its UMD bundle carries the CSS as a string.
const umd = readFileSync("node_modules/dockview-core/dist/dockview-core.js", "utf8");
const m = umd.match(/\.textContent = ("(?:[^"\\]|\\.)*");/);
if (!m) throw new Error("dockview stylesheet not found");
writeFileSync(`${out}/dockview.css`, JSON.parse(m[1]));
const opts = {
  entryPoints: ["src/main.tsx"],
  bundle: true,
  minify: true,
  sourcemap: false,
  format: "esm",
  target: ["es2022"],
  jsx: "automatic",
  jsxImportSource: "preact",
  outfile: `${out}/app.js`,
  legalComments: "external",
  logLevel: "info",
};
if (process.argv.includes("--watch")) {
  const ctx = await esbuild.context(opts);
  await ctx.watch();
} else {
  await esbuild.build(opts);
}

import esbuild from "esbuild";
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const repoRoot = path.resolve(__dirname, "..");
const outPath = path.join(repoRoot, "gemini2anti", "ui_panel.html");
const templatePath = path.join(__dirname, "template.html");

const result = await esbuild.build({
  entryPoints: [path.join(__dirname, "app.js")],
  bundle: true,
  format: "iife",
  minify: true,
  target: ["es2020"],
  write: false,
  platform: "browser",
  logLevel: "info",
});

const js = result.outputFiles[0].text;
const template = fs.readFileSync(templatePath, "utf8");
const safeJs = js.replaceAll("</script", "<\\/script");
const finalHtml = template.replace("<!--__APP_SCRIPT__-->", () => `<script>${safeJs}</script>`);

fs.writeFileSync(outPath, finalHtml, "utf8");
console.log(`Built ${outPath} (${(Buffer.byteLength(finalHtml, "utf8") / 1024).toFixed(1)} KiB)`);

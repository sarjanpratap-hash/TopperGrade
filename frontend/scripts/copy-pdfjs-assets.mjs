/**
 * Copies Mozilla PDF.js browser bundles into /public.
 * Served as static ESM — loaded at runtime with webpackIgnore (never webpack-bundled).
 */
import fs from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";
import { createRequire } from "node:module";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const require = createRequire(import.meta.url);

const pdfjsRoot = path.dirname(require.resolve("pdfjs-dist/package.json"));
const publicDir = path.join(__dirname, "..", "public");

const assets = [
  { src: path.join(pdfjsRoot, "build", "pdf.min.mjs"), dest: "pdf.min.mjs" },
  { src: path.join(pdfjsRoot, "build", "pdf.worker.min.mjs"), dest: "pdf.worker.min.mjs" },
];

fs.mkdirSync(publicDir, { recursive: true });

for (const { src, dest } of assets) {
  if (!fs.existsSync(src)) {
    throw new Error(`Missing pdfjs asset: ${src}. Run: npm install pdfjs-dist`);
  }
  fs.copyFileSync(src, path.join(publicDir, dest));
  console.log(`Copied ${path.basename(src)} -> public/${dest}`);
}

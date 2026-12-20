import { copyFileSync, existsSync, mkdirSync } from "node:fs";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = dirname(fileURLToPath(import.meta.url));
const webRoot = resolve(__dirname, "..");
const srcWorker = resolve(webRoot, "node_modules/pdfjs-dist/build/pdf.worker.min.mjs");
const destDir = resolve(webRoot, "public");
const destWorker = resolve(destDir, "pdf.worker.min.mjs");

if (existsSync(srcWorker)) {
  mkdirSync(destDir, { recursive: true });
  copyFileSync(srcWorker, destWorker);
  console.log(`[pdf.js] Copied worker to ${destWorker}`);
} else {
  console.warn(`[pdf.js] Worker source not found at ${srcWorker}`);
}

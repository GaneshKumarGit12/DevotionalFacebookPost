import { copyFileSync, mkdirSync, readFileSync, writeFileSync } from "node:fs";
import { execSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const frontendDir = path.resolve(__dirname, "..");
const repoRoot = path.resolve(frontendDir, "..");
const backendDataDir = path.join(repoRoot, "backend", "app", "data");
const frontendDataDir = path.join(frontendDir, "src", "data");
const docsDir = path.join(repoRoot, "docs");

// 1. Keep frontend static catalogue synced with backend/app/data
mkdirSync(frontendDataDir, { recursive: true });
for (const file of ["deities.json", "occasions.json", "templates.json"]) {
  copyFileSync(path.join(backendDataDir, file), path.join(frontendDataDir, file));
}

// 2. Build static GitHub Pages bundle into ../docs
execSync("npx vite build --base=./ --outDir=../docs --emptyOutDir", {
  cwd: frontendDir,
  stdio: "inherit",
  env: {
    ...process.env,
    VITE_STATIC_MODE: "true",
  },
});

// 3. Emit repo-root index.html pointing at ./docs/assets/* so GitHub Pages
//    configured with "Deploy from a branch -> main -> / (root)" serves the
//    Devotional Post Studio home page directly at the root URL.
const docsIndexHtml = readFileSync(path.join(docsDir, "index.html"), "utf-8");
const rootIndexHtml = docsIndexHtml
  .replace(/href="\.\/assets\//g, 'href="./docs/assets/')
  .replace(/src="\.\/assets\//g, 'src="./docs/assets/');

writeFileSync(path.join(repoRoot, "index.html"), rootIndexHtml, "utf-8");
writeFileSync(path.join(repoRoot, ".nojekyll"), "", "utf-8");

console.log("GitHub Pages build ready: root index.html, .nojekyll, and docs/assets/* updated.");

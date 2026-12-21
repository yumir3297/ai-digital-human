import { cp, mkdir, readFile, rm, writeFile } from "node:fs/promises";
import { dirname, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
const source = resolve(root, "public");
const target = process.argv[2];
const mode = process.env.PUBLIC_BUILD_MODE || "licensed";

if (!["tourist", "admin"].includes(target) || !["licensed", "internal"].includes(mode)) {
  throw new Error("usage: PUBLIC_BUILD_MODE=licensed|internal node scripts/prepare-public.mjs tourist|admin");
}

const output = resolve(root, `.public-${target}`);
await rm(output, { recursive: true, force: true });
await mkdir(output, { recursive: true });
if (mode === "internal") {
  for (const name of ["assets", "models", "motions", "favicon.svg"]) {
    await cp(resolve(source, name), resolve(output, name), { recursive: true });
  }
} else {
  const leafletLicense = await readFile(resolve(root, "node_modules/leaflet/LICENSE"), "utf8");
  await mkdir(resolve(output, "licenses"), { recursive: true });
  await writeFile(resolve(output, "licenses/Leaflet-BSD-2-Clause.txt"), leafletLicense);
  await writeFile(resolve(output, "favicon.svg"), `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="16" fill="#18352b"/><path d="M12 45 30 18l22 27z" fill="#dce7d7"/></svg>`);
  // Explicitly allowed, authored by this project: a simple local landscape.
  await writeFile(resolve(output, "licensed-landscape.svg"), `
<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 1600 900"><defs><linearGradient id="s" y2="1"><stop stop-color="#142c2d"/><stop offset="1" stop-color="#c5a96a"/></linearGradient></defs><path fill="url(#s)" d="M0 0h1600v900H0z"/><circle cx="1210" cy="190" r="92" fill="#f2dba0" opacity=".8"/><path fill="#24473b" d="m0 610 330-260 280 230 300-320 360 350 330-260v550H0z"/><path fill="#18352b" d="m0 740 300-170 280 160 310-190 310 190 400-170v340H0z"/></svg>`);
  await mkdir(resolve(output, "offline/help"), { recursive: true });
  await writeFile(resolve(output, "offline/help/contacts.json"), JSON.stringify({ contacts: [] }));
  await mkdir(resolve(output, "offline/map"), { recursive: true });
  await writeFile(resolve(output, "offline/map/map-meta.json"), JSON.stringify({ version: 1, attribution: "原创离线示意底图", tiles: [] }));
  await writeFile(resolve(output, "offline/map/placeholder-scenic-map.svg"), `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 640 400"><rect width="640" height="400" fill="#e7eee6"/><path d="M0 300 160 160l130 100 140-150 210 170v120H0z" fill="#91aa92"/><text x="320" y="360" text-anchor="middle" font-size="22" fill="#24473b">离线示意图</text></svg>`);
}
if (target === "tourist") {
  await cp(resolve(source, "recorder-worklet.js"), resolve(output, "recorder-worklet.js"));
  await mkdir(resolve(output, "offline"), { recursive: true });
  if (mode === "internal") await cp(resolve(source, "offline"), resolve(output, "offline"), { recursive: true });
}

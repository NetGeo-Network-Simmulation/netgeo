// Emits deterministic SVG masters (fixed roughjs seeds) into packaging/icons/svg/.
// Dev-only: needs roughjs (MIT). Run: ROUGHJS=<path to roughjs dir> node tools/icons/make_app_icon.mjs
// Then: python tools/icons/rasterize_app_icon.py (PySide6 + Pillow).
import { writeFileSync, mkdirSync } from "node:fs";
import { fileURLToPath } from "node:url";
import path from "node:path";

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../..");
const rjs = process.env.ROUGHJS || path.join(root, "frontend/node_modules/roughjs");
import { createRequire } from "node:module";
const rough = createRequire(import.meta.url)(path.join(rjs, "bundled/rough.cjs.js"));
const gen = rough.generator();

// ONE variant (light theme only). Colours come from the light block of frontend/src/theme/tokens.ts: tile = bg-0, strokes = fg ink, brown accent = link + nodes.
import { readFileSync } from "node:fs";
const tk = readFileSync(path.join(root, "frontend/src/theme/tokens.ts"), "utf8");
const hex = (v) => /^\d+ \d+ \d+$/.test(v) ? "#" + v.split(" ").map((n) => (+n).toString(16).padStart(2, "0")).join("").toUpperCase() : v.toUpperCase();
const L = tk.slice(tk.indexOf("  light: {"));
const tok = (k) => { const m = L.match(new RegExp(`'${k}': '([^']+)'`)); if (!m) throw new Error(`token ${k} missing`); return hex(m[1]); };
const PAPER = tok("--ng-bg-0"), INK = tok("--ng-fg-rgb"), BROWN = tok("--ng-accent-rgb");
// size class -> stroke scale, roughness, multistroke, node diameter, draw meridian/equator
const CLASSES = {
  64: { k: 1, r: 1.1, multi: true, node: 12, detail: true },
  32: { k: 1.6, r: 0.5, multi: false, node: 12, detail: true },
  16: { k: 2.4, r: 0.25, multi: false, node: 15, detail: false },
};
const link = [[33, 33], [54, 24], [68, 40], [60, 62], [42, 70]];
const nodes = [[33, 33], [68, 40], [42, 70]];

const f = (n) => +n.toFixed(2);
function paths(d, stroke, sw, extra) {
  return gen.toPaths(d).map((p) => {
    const filled = p.fill && p.fill !== "none";
    return `<path d="${p.d.replace(/-?\d+\.\d+/g, (m) => f(+m))}" fill="${filled ? p.fill : "none"}" stroke="${filled ? "none" : stroke}" stroke-width="${filled ? 0 : sw}" stroke-linecap="round" stroke-linejoin="round"${extra || ""}/>`;
  });
}

mkdirSync(path.join(root, "packaging/icons/svg"), { recursive: true });
for (const [size, c] of Object.entries(CLASSES)) {
  const base = { roughness: c.r, disableMultiStroke: !c.multi, bowing: 1 };
  const out = [];
  out.push(...paths(gen.circle(50, 50, 64, { ...base, seed: 11 }), INK, 2.4 * c.k));
  if (c.detail) {
    out.push(...paths(gen.ellipse(50, 50, 28, 64, { ...base, seed: 23 }), INK, 1.6 * c.k));
    out.push(...paths(gen.curve([[20, 44], [50, 40], [80, 44]], { ...base, seed: 37 }), INK, 1.4 * c.k));
  }
  out.push(...paths(gen.curve(link, { ...base, seed: 41 }), BROWN, 3.6 * c.k));
  nodes.forEach(([x, y], i) =>
    out.push(`<circle cx="${x}" cy="${y}" r="${c.node / 2}" fill="${BROWN}"/>`));
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="512" height="512">
<title>NetGeo</title>
<rect x="4" y="4" width="92" height="92" rx="22" fill="${PAPER}" stroke="${INK}" stroke-opacity="0.22" stroke-width="1.5"/>
${out.join("\n")}
</svg>
`;
  writeFileSync(path.join(root, `packaging/icons/svg/netgeo-${size}.svg`), svg);
  if (size === "64") writeFileSync(path.join(root, "frontend/public/netgeo.svg"), svg);
}

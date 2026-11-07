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

// Monochrome: only the node dots use the accent. Colours come from frontend/src/theme/tokens.ts (dark-first); a palette swap only needs a rerun.
import { readFileSync } from "node:fs";
const tk = readFileSync(path.join(root, "frontend/src/theme/tokens.ts"), "utf8");
const block = (from, to) => tk.slice(tk.indexOf(from), to ? tk.indexOf(to) : undefined);
const hex = (v) => /^\d+ \d+ \d+$/.test(v) ? "#" + v.split(" ").map((n) => (+n).toString(16).padStart(2, "0")).join("").toUpperCase() : v.toUpperCase();
const tok = (b, k) => { const m = b.match(new RegExp(`'${k}': '([^']+)'`)); if (!m) throw new Error(`token ${k} missing`); return hex(m[1]); };
const D = block("  dark: {", "  light: {"), L = block("  light: {");
const PAPER = tok(D, "--ng-bg-1"), INK = tok(D, "--ng-fg-rgb"), BLUE = tok(D, "--ng-accent-rgb");
const LIGHT = { t: tok(L, "--ng-bg-0"), i: tok(L, "--ng-fg-rgb"), a: tok(L, "--ng-accent-rgb") };
// size class -> stroke scale, roughness, multistroke, node diameter, draw meridian/equator
const CLASSES = {
  64: { k: 1, r: 1.1, multi: true, node: 10, detail: true },
  32: { k: 1.6, r: 0.5, multi: false, node: 10, detail: true },
  16: { k: 2.4, r: 0.25, multi: false, node: 13, detail: false },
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
  out.push(...paths(gen.curve(link, { ...base, seed: 41 }), INK, 2.4 * c.k));
  nodes.forEach(([x, y], i) =>
    out.push(`<circle cx="${x}" cy="${y}" r="${c.node / 2}" fill="${BLUE}"/>`));
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 100 100" width="512" height="512">
<title>NetGeo</title>
<rect x="4" y="4" width="92" height="92" rx="22" fill="${PAPER}" stroke="${INK}" stroke-opacity="0.14" stroke-width="1.5"/>
${out.join("\n")}
</svg>
`;
  writeFileSync(path.join(root, `packaging/icons/svg/netgeo-${size}.svg`), svg);
  if (size === "64") {
    // Favicon: same geometry; light browsers get the light-theme tokens (bg-0, fg, accent).
    const css = `<style>.t{fill:${PAPER}}.i,.e{stroke:${INK}}.n{fill:${BLUE}}@media (prefers-color-scheme:light){.t{fill:${LIGHT.t}}.i,.e{stroke:${LIGHT.i}}.n{fill:${LIGHT.a}}}</style>`;
    const fav = svg
      .replace(`<rect x="4"`, `${css}\n<rect class="t e" x="4"`)
      .replace(`fill="${PAPER}" stroke="${INK}" stroke-opacity`, `stroke-opacity`)
      .replaceAll(`stroke="${INK}" stroke-width`, `class="i" stroke-width`)
      
      .replaceAll(`<circle cx`, `<circle class="n" cx`).replaceAll(` fill="${BLUE}"/>`, `/>`);
    writeFileSync(path.join(root, "frontend/public/netgeo.svg"), fav);
  }
}

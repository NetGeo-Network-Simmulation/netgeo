/**
 * NetGeo design tokens — single source of truth for the design system.
 *
 * NetGeo's visual identity blends a professional GIS workstation (ArcGIS Pro),
 * a modern IDE (VS Code), and a flexible creative workspace (Figma/Blender).
 * Tokens are exposed three ways so every layer stays in sync:
 *   1. Tailwind (static palette)            → tailwind.config.js
 *   2. TypeScript (canvas / inline styles)  → this module
 *   3. CSS custom properties on <html>      → applyTheme(), drives theming
 *
 * Themes (03_UI_UX_GUIDELINES §Theme): Light · Dark · High contrast.
 */
import type { NodeKind } from '@/api/types';

export type ThemeMode = 'light' | 'dark' | 'high-contrast';

/**
 * Semantic color tokens (03_UI_UX_GUIDELINES §Color Tokens).
 * Primary/Secondary/Success/Warning/Danger/Info form the accent system; the
 * neutral ramp + surface tokens are theme-dependent (see THEMES below).
 */
export const semantic = {
  // Full warm-clay across both themes (user pick 2026-07-13): coral
  // terracotta primary + warm teal secondary. Per-theme values live in THEMES
  // below; these defaults mirror the dark (warm charcoal) theme.
  primary: '#CD6E48', // terracotta — AA as text on charcoal (5.3:1) AND carries ink on fills (5.9:1)
  secondary: '#3BAFBF', // warm teal — AI / planning, legible on charcoal (6.4:1)
  success: '#27C28B',
  warning: '#F5A623',
  danger: '#FF4D4F',
  // Brightened from #27B5C2 (audit 2026-09-11: text-info on its own bg-info/20
  // chip fill measured 4.42:1 on dark charcoal, just under WCAG AA 4.5:1 for
  // normal text — see tailwind.config.js `info.DEFAULT`, kept in sync).
  info: '#38BBC7',
} as const;

/** Node-kind accent colors — mirror tailwind `colors.node` + used by canvas. */
export const nodeColors: Record<NodeKind, string> = {
  router: '#2F6BFF',
  switch: '#27C28B',
  host: '#8A93A6',
  ap: '#7C5CFC',
  cpe: '#007AFF',  // wireless client (map deploy)
  olt: '#F5A623',
  firewall: '#FF4D4F',
  server: '#27B5C2',
  cloud: '#3BC9DB',
};

/** Link-status colors for edges (up/down/admin-down/unknown). */
export const linkStatusColors = {
  up: '#27C28B',
  down: '#FF4D4F',
  admin_down: '#F5A623',
  // Physically errored (NG-PH-03): cable over its rated max length. Amber-red
  // to read as a fault distinct from an operator-driven admin_down.
  errored: '#FF7A45',
  unknown: '#8A93A6',
} as const;

/**
 * Per-theme CSS custom properties. Every shell surface reads these (via the
 * Tailwind aliases `surface`, `panel`, `fg`, …) so switching the theme re-skins
 * the whole chrome with zero per-component branching.
 */
type ThemeVars = Record<string, string>;

export const THEMES: Record<ThemeMode, ThemeVars> = {
  dark: {
    // Full warm-clay dark (user pick 2026-07-13): warm charcoal ink, NOT
    // navy/blue. Three layers read as layers — ground (darkest) < surface <
    // elevated. Warm charcoal keeps the coral accent feeling native, not glued on.
    '--ng-bg-0': '#1A1917', // soft warm charcoal ground (darkest layer, L*~9)
    '--ng-bg-1': '#1E1D1B', // app background (L*~11)
    '--ng-surface': 'rgba(37,36,33,0.72)', // #252421 glass surface
    '--ng-surface-2': 'rgba(43,41,38,0.72)', // #2B2926 elevated glass
    '--ng-panel': '#252421', // docked panels (+3.4 L*)
    '--ng-panel-2': '#2B2926', // elevated panel (+2.5 L*)
    '--ng-border': 'rgba(234,230,222,0.10)',
    '--ng-border-strong': 'rgba(234,230,222,0.18)',
    '--ng-fg': '#EAE6DE', // soft bone, 13.5:1 on ground (not glaring)
    // 2.5D icon faces (neutral, readable on both themes)
    '--ng-icon-top': '#9A938A', // lighter top face
    '--ng-icon-front': '#7A736B', // clay-slate body: 3.1-3.8:1 on every dark ground, 4.7:1 under white glyphs
    '--ng-icon-side': '#5C564F', // darker side face
    '--ng-icon-glyph': '#FFFFFF',
    '--ng-icon-hi': 'rgba(255,255,255,0.30)', // top-edge highlight on the icon body
    '--ng-fg-muted': '#BDB9B1', // 8.6:1
    '--ng-fg-subtle': '#A39F97', // 6.4:1
    // Alpha-capable channels for the theme-aware `fg`/`recess` Tailwind aliases
    // (replace hardcoded text-white/border-white/bg-white and bg-black wells).
    // Dark uses ivory/warm-ink so `text-fg/NN` stays warm; light inverts to ink.
    '--ng-fg-rgb': '234 230 222', // bone
    '--ng-recess-rgb': '22 21 19', // warm near-black recessed wells
    '--ng-glass-bg': 'rgba(37,36,33,0.62)',
    '--ng-glass-border': 'rgba(234,230,222,0.08)',
    '--ng-elevate': '0 16px 50px rgba(0,0,0,0.55)', // soft warm-charcoal drop
    // Accent = warm coral #D97757. One token serves both roles: reads as
    // text/link on charcoal (5.3:1 on surface, AA) AND carries warm ink on the
    // coral fill (5.9:1). Channels power `bg-accent/NN` alpha modifiers.
    '--ng-accent-rgb': '210 122 88', // #D27A58 muted terracotta, CTA/selection only
    '--ng-accent-soft': '#DB8A68', // lighter terracotta — hover fill
    '--ng-accent-fg': '#1E1D1B', // ink on the accent fill (5.4:1)
    '--ng-primary': semantic.primary,
    '--ng-secondary': semantic.secondary,
    '--ng-success': semantic.success,
    '--ng-warning': semantic.warning,
    '--ng-danger': semantic.danger,
    '--ng-info': semantic.info,
    // Channels behind the Tailwind `success`/`warning`/`danger`/`info` aliases; `unknown` is the link-light colour.
    '--ng-success-rgb': '39 194 139',
    '--ng-warning-rgb': '245 166 35',
    '--ng-danger-rgb': '255 77 79',
    '--ng-info-rgb': '56 187 199',
    '--ng-unknown': semantic.warning,
  },
  light: {
    // Full warm-clay (user pick 2026-07-13): warm ivory/cream surfaces,
    // ink text, terracotta accent. Three layers read as layers — cream ground
    // (canvas) < ivory panels < white elevated surfaces.
    '--ng-bg-0': '#E6DDCC', // warm sand canvas ground (darkest layer)
    '--ng-bg-1': '#EEE7DA', // radial-gradient partner, a step lighter
    // Warm ivory, not pure white (Surya QA 2026-09-20: "warna putihnya masih
    // terlalu silau" — .glass-strong's blur+saturate(180%) pushed the old
    // rgba(255,255,255,.92) surface toward a blown-out white glare on TopBar
    // and every card/modal built on it). Composited over the light canvas
    // (--ng-bg-1 #F3F1EA) this drops relative luminance 0.99 -> 0.88 while
    // every existing text/surface pair stays >= its prior WCAG tier (ink
    // 18.3:1 -> 16.4:1, fg-muted 5.5:1 -> 4.93:1, accent 5.6:1 -> 5.0:1 — all
    // still >= AA 4.5:1 for the body-text pairs that need it).
    '--ng-surface': 'rgba(247,242,232,0.92)',
    '--ng-surface-2': 'rgba(251,248,241,0.94)',
    '--ng-panel': '#F7F2E8', // warm paper docked panels
    '--ng-panel-2': '#EAE2D4', // recessed panel
    '--ng-border': 'rgba(42,33,27,0.14)',
    '--ng-border-strong': 'rgba(42,33,27,0.24)',
    '--ng-fg': '#2A211B', // brown ink
    '--ng-icon-top': '#8D857A',
    '--ng-icon-front': '#6F675C', // clay-slate body: 4.1-5.0:1 on every light ground, 5.6:1 under white glyphs
    '--ng-icon-side': '#51493F',
    '--ng-icon-glyph': '#FFFFFF',
    '--ng-icon-hi': 'rgba(255,255,255,0.42)',
    '--ng-fg-muted': '#66594D', // warm umber
    '--ng-fg-subtle': '#6E6154', // AA on sand panels
    '--ng-fg-rgb': '42 33 27', // ink — legible foreground/hairline on clay surfaces
    '--ng-recess-rgb': '58 46 38', // warm brown-black recessed wells
    '--ng-glass-bg': 'rgba(247,242,232,0.82)', // same warm-ivory softening as --ng-surface above
    '--ng-glass-border': 'rgba(42,33,27,0.14)',
    '--ng-elevate': '0 12px 34px rgba(80,60,45,0.14)', // warm claymorphism shadow
    // Deep terracotta (not the bright #D97757 fill) so it doubles as text/link
    // on ivory (5.4:1) and carries white on fills (5.7:1). Brand coral #D97757
    // lives in --ng-accent-soft for decorative/hover fills.
    '--ng-accent-rgb': '168 75 42', // #A84B2A
    '--ng-accent-soft': '#CD6E48', // terracotta — hover / soft fills (pair with ink)
    '--ng-accent-fg': '#FFFFFF', // white on the deep terracotta fill
    '--ng-primary': '#A84B2A',
    '--ng-secondary': '#0E7C88', // teal — AI / planning
    '--ng-success': '#0F6B4B', // 4.8:1 on the darkest light ground (sand), 5.8:1 on panels
    '--ng-warning': '#8A4207', // 5.4:1 on sand
    '--ng-danger': '#C0392B',
    '--ng-info': '#096A74', // >=4.5:1 on every light panel/ground
    // Channels behind the Tailwind `success`/`warning`/`danger`/`info` aliases; `unknown` is the link-light colour.
    '--ng-success-rgb': '39 194 139',
    '--ng-warning-rgb': '245 166 35',
    '--ng-danger-rgb': '255 77 79',
    '--ng-info-rgb': '56 187 199',
    '--ng-unknown': '#8A4207',
  },
  'high-contrast': {
    // Black ground, white ink, opaque surfaces. Status colours are Okabe-Ito (sky blue / orange-vermillion /
    // yellow / grey) so they stay apart under protanopia, deuteranopia and tritanopia (contrast.test.ts).
    '--ng-bg-0': '#000000',
    '--ng-bg-1': '#000000',
    '--ng-surface': 'rgba(10,10,10,0.98)',
    '--ng-surface-2': 'rgba(20,20,20,0.98)',
    '--ng-panel': '#0A0A0A',
    '--ng-panel-2': '#141414',
    '--ng-border': 'rgba(255,255,255,0.50)',
    '--ng-border-strong': 'rgba(255,255,255,0.75)',
    '--ng-fg': '#FFFFFF',
    '--ng-icon-top': '#A6A6A6',
    '--ng-icon-front': '#737373',
    '--ng-icon-side': '#4D4D4D',
    '--ng-icon-glyph': '#FFFFFF',
    '--ng-icon-hi': 'rgba(255,255,255,0.45)',
    '--ng-fg-muted': '#E0E0E0',
    '--ng-fg-subtle': '#C8C8C8',
    '--ng-fg-rgb': '255 255 255',
    '--ng-recess-rgb': '0 0 0',
    '--ng-glass-bg': 'rgba(10,10,10,0.98)',
    '--ng-glass-border': 'rgba(255,255,255,0.50)',
    '--ng-elevate': '0 16px 50px rgba(0,0,0,0.8)',
    '--ng-accent-rgb': '255 255 255',
    '--ng-accent-soft': '#D6D6D6',
    '--ng-accent-fg': '#000000',
    '--ng-primary': '#FFFFFF',
    '--ng-secondary': '#E7A1C8',
    '--ng-success': '#56B4E9',
    '--ng-warning': '#F0E442',
    '--ng-danger': '#F07818',
    '--ng-info': '#E7A1C8',
    // Channels behind the Tailwind `success`/`warning`/`danger`/`info` aliases; `unknown` is the link-light colour.
    '--ng-success-rgb': '86 180 233',
    '--ng-warning-rgb': '240 228 66',
    '--ng-danger-rgb': '240 120 24',
    '--ng-info-rgb': '231 161 200',
    '--ng-unknown': '#B8B8B8',
  },
};

/**
 * Apply a theme mode: toggles Tailwind `dark`/`hc` classes and writes the CSS
 * variable set onto <html>. Idempotent — safe to call on every mount/change.
 */
export function applyTheme(mode: ThemeMode): void {
  const root = document.documentElement;
  // High contrast is a dark theme (`dark:` utilities apply) with `hc` overrides on top.
  root.classList.toggle('dark', mode !== 'light');
  root.classList.toggle('hc', mode === 'high-contrast');
  root.dataset.theme = mode;

  const vars = THEMES[mode];
  for (const [key, value] of Object.entries(vars)) {
    root.style.setProperty(key, value);
  }
  root.style.setProperty('color-scheme', mode === 'light' ? 'light' : 'dark');
}

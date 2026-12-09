#!/usr/bin/env node
// Bring a brand into a composition: colours and fonts as CSS variables, the
// burned-in captions styled to the brand, and the brand's own stylesheet,
// fonts and logos copied in beside the composition.
//
//   node brand.js profile.json --into comp-folder [--dry-run]
//
// Writes comp-folder/brand/brand.css (link it from comp.html after stage.css)
// and comp-folder/brand/brand.json (what the brand asks of a video: its rules,
// logos and end card, for whoever designs the composition to read). Prints
// the variables it defined.
//
// The profile is JSON; every part is optional:
//   font:        { css_family, caption ("Inter SemiBold"), heading, eyebrow }
//   colour:      { primary, text, muted, background, surface, accent, ... }  -> --brand-<name>
//   captions:    { size, text, plate, plate_alpha, max_chars_per_line }
//   composition: { css, fonts, logos, html_class, logo_light, logo_dark }  (paths: absolute, ~/, or
//                relative to the profile's folder or a folder above it)
//   end_card:    { url, hold_s }       rules: [ "..." ]       label, name

import fs from "node:fs";
import os from "node:os";
import path from "node:path";
import { pathToFileURL } from "node:url";

const USAGE = "Usage: node brand.js profile.json --into comp-folder [--dry-run]";
const MAX_COPY_BYTES = 50 * 1024 * 1024;

export function parseArgs(argv) {
  const a = { profile: null, into: null, dryRun: false };
  const args = argv.slice(2);
  for (let i = 0; i < args.length; i++) {
    const k = args[i];
    if (k === "--into") {
      if (i + 1 >= args.length) throw new Error(`--into needs a folder.\n${USAGE}`);
      a.into = args[++i];
    } else if (k === "--dry-run") a.dryRun = true;
    else if (k.startsWith("--")) throw new Error(`Unknown option "${k}".\n${USAGE}`);
    else if (!a.profile) a.profile = k;
    else throw new Error(`Unexpected argument "${k}".\n${USAGE}`);
  }
  if (!a.profile) throw new Error(`No profile given.\n${USAGE}`);
  if (!a.into) throw new Error(`--into is needed: the folder the composition is in.\n${USAGE}`);
  return a;
}

// A path from the profile: absolute, ~/..., or relative to the profile's folder or one above it.
export function findPath(p, profileFile) {
  if (!p) return null;
  if (p.startsWith("~/")) p = path.join(os.homedir(), p.slice(2));
  if (path.isAbsolute(p)) return fs.existsSync(p) ? p : null;
  for (let dir = path.dirname(path.resolve(profileFile)); ; dir = path.dirname(dir)) {
    const f = path.join(dir, p);
    if (fs.existsSync(f)) return f;
    if (path.dirname(dir) === dir) return null;
  }
}

const WEIGHTS = { thin: 100, extralight: 200, light: 300, regular: 400, book: 400, medium: 500, semibold: 600, demibold: 600, bold: 700, extrabold: 800, black: 900 };

// "Inter SemiBold" -> { family: "Inter", weight: 600 }
export function fontFace(name) {
  const words = String(name).trim().split(/\s+/);
  const w = WEIGHTS[words.at(-1).toLowerCase().replace(/[-_]/g, "")];
  return w && words.length > 1 ? { family: words.slice(0, -1).join(" "), weight: w } : { family: words.join(" "), weight: null };
}

const quoteFamily = (f) => (/^[\w-]+$/.test(f) ? f : `"${f.replace(/"/g, "")}"`);

function rgba(hex, alpha) {
  const m = /^#?([0-9a-f]{6})$/i.exec(String(hex || ""));
  if (!m) return hex || null;
  const n = parseInt(m[1], 16);
  return `rgb(${n >> 16} ${(n >> 8) & 255} ${n & 255} / ${alpha ?? 1})`;
}

// -> { css, vars } for a profile. hasProfileCss: whether brand/profile.css was copied in.
export function brandCss(profile, hasProfileCss) {
  const vars = {};
  for (const [k, v] of Object.entries(profile.colour || {})) if (typeof v === "string") vars[`--brand-${k.replace(/_/g, "-")}`] = v;
  const font = profile.font || {};
  if (font.css_family) vars["--brand-font"] = font.css_family;
  else if (font.family) vars["--brand-font"] = `${quoteFamily(font.family)}, system-ui, sans-serif`;
  if (font.heading) vars["--brand-heading-font"] = `${quoteFamily(fontFace(font.heading).family)}, var(--brand-font)`;
  if (font.eyebrow) vars["--brand-eyebrow-font"] = `${quoteFamily(fontFace(font.eyebrow).family)}, ui-monospace, monospace`;

  const out = [`/* Written by brand.js from the ${profile.label || profile.name || "brand"} profile. Run it again rather than editing. */`];
  if (hasProfileCss) out.push(`@import url("profile.css");`);
  out.push(":root {", ...Object.entries(vars).map(([k, v]) => `  ${k}: ${v};`), "}");
  const cap = profile.captions;
  if (cap) {
    const face = font.caption ? fontFace(font.caption) : null;
    const rules = [];
    if (face) rules.push(`font-family: ${quoteFamily(face.family)}, var(--brand-font, system-ui), sans-serif;`);
    if (face?.weight) rules.push(`font-weight: ${face.weight};`);
    if (cap.size) rules.push(`font-size: ${cap.size}px;`);
    if (cap.text) rules.push(`color: ${cap.text};`);
    if (cap.plate) rules.push(`background: ${rgba(cap.plate, cap.plate_alpha)};`);
    if (cap.max_chars_per_line) rules.push(`max-width: min(90%, ${cap.max_chars_per_line + 2}ch);`);
    if (rules.length) out.push("#captions {", ...rules.map((r) => "  " + r), "}");
  }
  return { css: out.join("\n") + "\n", vars };
}

function dirBytes(dir) {
  let n = 0;
  for (const e of fs.readdirSync(dir, { withFileTypes: true })) {
    const f = path.join(dir, e.name);
    n += e.isDirectory() ? dirBytes(f) : fs.statSync(f).size;
  }
  return n;
}

function listFiles(dir, base = dir) {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) =>
    e.isDirectory() ? listFiles(path.join(dir, e.name), base) : [path.relative(base, path.join(dir, e.name)).split(path.sep).join("/")]);
}

function main() {
  const a = parseArgs(process.argv);
  if (!fs.existsSync(a.profile)) throw new Error(`Profile not found: ${a.profile}`);
  const profile = JSON.parse(fs.readFileSync(a.profile, "utf-8"));
  const comp = profile.composition || {};
  const dest = path.join(path.resolve(a.into), "brand");
  const notes = [];

  const cssFile = findPath(comp.css, a.profile);
  if (comp.css && !cssFile) notes.push(`The profile's stylesheet was not found: ${comp.css}`);
  const copies = [];
  if (cssFile) copies.push({ from: cssFile, to: path.join(dest, "profile.css") });
  for (const kind of ["fonts", "logos"]) {
    const dir = findPath(comp[kind], a.profile);
    if (comp[kind] && !dir) { notes.push(`The profile's ${kind} folder was not found: ${comp[kind]}`); continue; }
    if (!dir) continue;
    if (!fs.statSync(dir).isDirectory()) { notes.push(`${comp[kind]} is not a folder.`); continue; }
    if (dirBytes(dir) > MAX_COPY_BYTES) { notes.push(`The ${kind} folder is over 50 MB, so it was not copied: ${dir}`); continue; }
    copies.push({ from: dir, to: path.join(dest, kind), dir: true });
  }
  const { css, vars } = brandCss(profile, !!cssFile);
  const logos = copies.find((c) => c.to.endsWith("logos"));
  const info = {
    name: profile.name ?? null, label: profile.label ?? null, html_class: comp.html_class || null,
    logos: logos ? listFiles(logos.from).map((f) => `brand/logos/${f}`) : [],
    logo_light: comp.logo_light ? `brand/logos/${comp.logo_light}` : null,
    logo_dark: comp.logo_dark ? `brand/logos/${comp.logo_dark}` : null,
    end_card: profile.end_card ?? null, rules: profile.rules ?? [],
  };

  if (!a.dryRun) {
    fs.mkdirSync(dest, { recursive: true });
    for (const c of copies) {
      if (c.dir) fs.cpSync(c.from, c.to, { recursive: true });
      else fs.copyFileSync(c.from, c.to);
    }
    fs.writeFileSync(path.join(dest, "brand.css"), css, "utf-8");
    fs.writeFileSync(path.join(dest, "brand.json"), JSON.stringify(info, null, 2) + "\n", "utf-8");
  }
  console.log(JSON.stringify({
    success: true, ...(a.dryRun ? { dry_run: true } : {}), wrote: path.join(dest, "brand.css"),
    link: `<link rel="stylesheet" href="brand/brand.css">  (in comp.html, after stage.css)`,
    ...(info.html_class ? { html_class: `add class="${info.html_class}" to <html>` } : {}),
    variables: vars, copied: copies.map((c) => path.relative(path.resolve(a.into), c.to)),
    logos: info.logos, rules: info.rules, end_card: info.end_card,
    ...(notes.length ? { notes } : {}),
  }, null, 2));
}

if (process.argv[1] && import.meta.url === pathToFileURL(path.resolve(process.argv[1])).href) {
  try {
    main();
  } catch (err) {
    console.error(JSON.stringify({ success: false, error: err.message }, null, 2));
    process.exit(1);
  }
}

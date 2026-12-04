import { createHash } from "node:crypto";
import { mkdirSync, readdirSync, readFileSync, writeFileSync } from "node:fs";
import { basename, dirname, join, relative, resolve } from "node:path";
import { pathToFileURL } from "node:url";

const [profile, distArg, reportArg, kitArg, evidenceArg] = process.argv.slice(2);
if (!["public", "native"].includes(profile) || !distArg || !reportArg ||
    (profile === "native" && (!kitArg || !evidenceArg))) {
  throw Error("Usage: node scripts/check_brand.mjs public|native DIST REPORT [KIT EVIDENCE]");
}

const dist = resolve(distArg);
const report = resolve(reportArg);
const checks = [];
const hash = (bytes) => createHash("sha256").update(bytes).digest("hex");
const read = (path) => readFileSync(path, "utf8");
const json = (path) => JSON.parse(read(path).replace(/^\uFEFF/, ""));

function files(directory) {
  return readdirSync(directory, { recursive: true, withFileTypes: true })
    .filter((entry) => entry.isFile())
    .map((entry) => join(entry.parentPath, entry.name))
    .sort();
}

async function check(id, source, expected, component, method, run, severity = "high") {
  const result = { id, source, expected, component, method, severity, evidence: [] };
  try {
    const measurement = await run();
    Object.assign(result, measurement);
    result.status ||= "Passed";
  } catch (error) {
    result.status = "Failed";
    result.actual = "Verification failed";
    result.deviation = error.message;
  }
  result.deviation ||= "";
  checks.push(result);
}

function requireCondition(condition, message) {
  if (!condition) throw Error(message);
}

const distFiles = files(dist);
const relativeName = (path) => relative(dist, path).replaceAll("\\", "/");
const sensitive = /-----BEGIN (?:RSA |EC |OPENSSH |ENCRYPTED )?PRIVATE KEY-----|\b(?:gh[pousr]_[A-Za-z0-9]{25,}|github_pat_[A-Za-z0-9_]{25,}|AKIA[A-Z0-9]{16}|sk-(?:proj-)?[A-Za-z0-9_-]{28,})\b/i;
const workstation = /(?:[C-Z]:[\\/]+(?:Users[\\/]|!_\w+)|file:\/\/\/)/i;
const map = /[#@]\s*sourceMappingURL\s*=/;
const neutral = /(?:--ap-brand-[a-z-]+\s*:|font-family\s*:\s*["']?manrope\b|davydov\.vercel\.app|@apelsinai\/ui|data:(?:font\/woff|application\/font))/i;

await check("BC-BUILD-01", "Public-Private Build Architecture", "Local, reproducible assets without source maps or credentials", profile, "Inspect generated paths and text", () => {
  requireCondition(distFiles.some((path) => relativeName(path) === "index.html"), "Missing index.html");
  for (const path of distFiles) {
    const name = relativeName(path);
    requireCondition(!/(?:^|\/)(?:\.env|\.git|node_modules|private|tmp)(?:[./]|$)|\.(?:map|log|bak)$/i.test(name), "Forbidden output path: " + name);
    if (!/\.(?:css|m?js|json|svg|html|txt)$/i.test(name)) continue;
    const content = read(path);
    requireCondition(!sensitive.test(content) && !workstation.test(content) && !map.test(content), "Restricted marker in " + name);
  }
  return { actual: distFiles.length + " files", evidence: ["index.html", "assets/"] };
});

if (profile === "public") {
  await check("BC-PUBLIC-01", "Brand Asset Publication Matrix", "Neutral Public bundle, no restricted assets", "Public", "Scan bundle and inspect neutral app identity", () => {
    for (const path of distFiles) {
      const name = relativeName(path);
      requireCondition(!/apelsinai-(?:mark|favicon)|manrope|brand-assets|\.(?:svg|woff2?|pdf|tgz)$/i.test(name), "Restricted resource: " + name);
      if (/\.(?:css|m?js|json|html)$/i.test(name)) {
        requireCondition(!neutral.test(read(path)), "Restricted brand payload: " + name);
      }
    }
    const html = read(join(dist, "index.html"));
    requireCondition(html.includes("REIP") && !/https?:\/\//.test(html), "Unexpected Public metadata or external resource");
    return { actual: "Package and private fonts absent from the distribution", evidence: ["index.html", "assets/"] };
  });
}

if (profile === "native") {
  const kit = resolve(kitArg);
  const standard = await import(pathToFileURL(join(kit, "standard.mjs")).href);
  const evidence = json(evidenceArg);
  let manifest;
  await check("BC-NATIVE-01", "Starter Kit manifest", "Pinned master and unmodified hashed artifacts", "Native", "Official verifyKit and bundle bytes", () => {
    manifest = standard.verifyKit(kit);
    requireCondition(manifest.releaseVersion === "1.0.0-rc.1" && manifest.technicalBaseline.ui === "0.4.0-rc.1" && manifest.technicalBaseline.tokens === "0.3.0", "Kit baseline mismatch");
    const originals = manifest.files.filter(({ path }) =>
      /\/apelsinai-(?:mark(?:-light|-mono-ink|-mono-paper)?\.svg|favicon-32\.png)$|\/manrope-[a-z]+-wght-normal\.woff2$/.test(path));
    requireCondition(originals.length === 7, "Expected seven source resources");
    for (const item of originals) {
      const stem = basename(item.path).replace(/\.[^.]+$/, "");
      const candidate = distFiles.filter((path) => basename(path).startsWith(stem + "-") && hash(readFileSync(path)) === item.sha256);
      requireCondition(candidate.length === 1, "Asset differs: " + stem);
    }
    return { actual: { inventory: manifest.files.length, assets: originals.length }, evidence: ["manifest.json", "dist/assets/"] };
  });
  await check("BC-CONFIG-01", "Starter Kit ProductConfig", "Valid Native configuration with 16 routes", "Application Shell", "Official validateProduct on observed configuration", () => {
    const config = evidence.productConfig;
    const errors = standard.validateProduct(config, kit);
    requireCondition(!errors.length && config.branding === "native" && config.navigation.length === 16 && config.name === "REIP", errors.join("\n") || "Unexpected product configuration");
    return { actual: { brand: config.branding, profile: config.profile, locale: config.locale, routes: config.navigation.length }, evidence: ["runtime.json#productConfig"] };
  });
  await check("BC-TOKENS-01", "Starter Kit token registry", "Known protected tokens, REIP roles resolve to pinned originals", "Typography and analytics", "Check native CSS references and browser role values", () => {
    const known = json(join(kit, "03-design-tokens/generated/tokens.resolved.json")).tokens;
    const allowed = new Set(Object.keys(known).map((name) => "--ap-" + name.replaceAll(".", "-")));
    const source = files(resolve("frontend/native")).filter((path) => path.endsWith(".css"));
    for (const path of source) {
      const css = read(path);
      requireCondition(!/--ap-[\w-]+\s*:/.test(css), "Protected token override in " + basename(path));
      const unknown = Array.from(css.matchAll(/var\((--ap-[\w-]+)/g), ([, name]) => name).filter((name) => !allowed.has(name));
      requireCondition(!unknown.length, "Unknown original role in " + basename(path) + ": " + unknown.join(", "));
    }
    requireCondition(evidence.themes?.length === 2 && evidence.themes.every((theme) =>
      theme.font && theme.roleCount >= 40 && theme.mismatches.length === 0), "Runtime token or local font mismatch");
    return { actual: evidence.themes.map(({ mode, roleCount, font }) => ({ mode, roleCount, font })), evidence: ["runtime.json#themes"] };
  });
  await check("BC-RUNTIME-01", "BM-01 and identity matrix", "Native identity, exact dist, local-only requests", "App header, sidebar, footer and metadata", "Browser run bound to official distribution digest", () => {
    requireCondition(evidence.bundleSha256 === standard.digestTree(dist), "Evidence does not match this distribution");
    requireCondition(evidence.native && evidence.brandMark && evidence.favicon && evidence.metadata && evidence.header && evidence.sidebar && evidence.footer && evidence.noExternal && !evidence.runtimeErrors, "Runtime identity or resource checks failed");
    return { actual: { browser: evidence.browser, checkedLocations: evidence.locations }, evidence: ["runtime.json"] };
  });
}

mkdirSync(dirname(report), { recursive: true });
const result = { profile, checks, failed: checks.filter((item) => item.status === "Failed").length };
writeFileSync(report, JSON.stringify(result, null, 2) + "\n");
writeFileSync(report.replace(/\.json$/, "") + ".md", [
  "# Brand Compliance · " + profile, "",
  ...checks.map((item) => "- " + item.id + " — " + item.status + (item.deviation ? " · " + item.deviation : "")), ""
].join("\n"));
console.log(checks.map((item) => item.id + " " + item.status + (item.deviation ? " " + item.deviation : "")).join("\n"));
process.exitCode = Number(result.failed > 0);

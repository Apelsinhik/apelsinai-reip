/* Local browser acceptance evidence. Serve the exact production build being audited. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const { pathToFileURL } = require("node:url");
const { chromium } = require("playwright");

const [input, output, dist, kit] = process.argv.slice(2);
if (!input || !output || Boolean(dist) !== Boolean(kit)) {
  throw Error(
    "Usage: node frontend/e2e/brand-audit.cjs ORIGIN OUTPUT [DIST KIT]",
  );
}
const origin = new URL(input).origin;
if (!["127.0.0.1", "localhost"].includes(new URL(origin).hostname)) {
  throw Error("Loopback browser evidence is required");
}
fs.mkdirSync(output, { recursive: true });
const screenshots = path.join(output, "screens");
fs.mkdirSync(screenshots, { recursive: true });
const axePath = require.resolve("axe-core/axe.min.js");
const widths = [320, 390, 768, 1024, 1440, 1920];
const roles = Array.from(
  fs
    .readFileSync(path.join(__dirname, "../native/theme.css"), "utf8")
    .matchAll(/(--[\w-]+):\s*var\((--ap-[\w-]+)\)/g),
  ([, alias, canonical]) => ({ alias, canonical }),
);
const audit = {
  layouts: [],
  axe: [],
  timings: [],
  themes: [],
  errors: [],
  requests: [],
  screens: [],
};

function save(name, data) {
  fs.writeFileSync(
    path.join(output, name),
    JSON.stringify(data, null, 2) + "\n",
  );
}

async function measure(page, width) {
  return page.evaluate((width) => {
    const content = document.querySelector("main");
    const body = document.documentElement;
    return {
      width,
      actual: body.scrollWidth,
      main: document.querySelectorAll("main").length,
      titles: content?.querySelectorAll("h1").length ?? 0,
      mainName: content?.querySelector("h1")?.textContent,
      docTitle: document.title,
      lang: body.lang,
      code: performance.getEntriesByType("navigation")[0]?.responseStatus,
    };
  }, width);
}

async function analysis(page, id, theme) {
  await page.addScriptTag({ path: axePath });
  const result = await page.evaluate(() =>
    window.axe.run({
      runOnly: {
        type: "tag",
        values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa", "wcag22aa"],
      },
      resultTypes: ["violations", "incomplete", "passes", "inapplicable"],
    }),
  );
  const summarize = (items) =>
    items.map(({ id, impact, nodes }) => ({
      id,
      impact,
      nodes: nodes.map(({ target, failureSummary }) => ({
        target,
        failureSummary,
      })),
    }));
  audit.axe.push({
    id,
    theme,
    version: result.testEngine.version,
    passed: result.passes.map((item) => item.id),
    violations: summarize(result.violations),
    incomplete: summarize(result.incomplete),
  });
}

(async () => {
  const browser = await chromium.launch({ channel: "msedge" });
  const context = await browser.newContext({
    viewport: { width: 1440, height: 960 },
    reducedMotion: "reduce",
  });
  const outside = new Set();
  const page = await context.newPage();
  await context.route("**/*", (route) => {
    const url = new URL(route.request().url());
    if (url.origin === origin) return route.continue();
    outside.add(url.origin);
    return route.abort();
  });
  page.on("pageerror", (error) => audit.errors.push(error.message));
  page.on("response", (response) => {
    if (response.url().match(/\.(woff2|png|svg|pmtiles)(?:\?|$)/))
      audit.requests.push({
        path: new URL(response.url()).pathname,
        status: response.status(),
      });
  });
  const runtime = {};
  try {
    await page.goto(origin + "/", { waitUntil: "domcontentloaded" });
    const routes = await page.locator(".sidebar nav a").evaluateAll((items) =>
      items.map((link) => ({
        id:
          link.dataset.navigationId ||
          new URL(link.href).pathname.split("/").at(-1),
        href: new URL(link.href).pathname,
        label: link.textContent.trim(),
      })),
    );
    assert.equal(routes.length, 16);
    Object.assign(
      runtime,
      await page.evaluate(() => {
        const d = document.documentElement.dataset;
        const favicon = document
          .querySelector('link[rel="icon"]')
          ?.getAttribute("href");
        const metadata =
          document
            .querySelector('meta[name="application-name"]')
            ?.getAttribute("content") ?? "";
        return {
          native: d.reipEdition === "native",
          brandMark: Boolean(
            document.querySelector(".sidebar img[src*='apelsinai-mark']"),
          ),
          favicon: favicon?.includes("apelsinai-favicon"),
          metadata:
            metadata.includes("REIP") &&
            document.title.includes("APELSINAI REIP"),
          header: Boolean(document.querySelector(".topbar nav[aria-label]")),
          sidebar: Boolean(document.querySelector(".sidebar nav")),
          footer: Boolean(document.querySelector("footer .shell-footer")),
          attributes: {
            branding: d.branding,
            profile: d.profile,
            density: d.density,
            locale: d.locale,
            theme: d.theme,
            sidebar: document.querySelector(".shell")?.dataset.sidebar,
            lang: document.documentElement.lang,
          },
          descriptor: document.querySelector(".shell-footer span")?.textContent,
        };
      }),
    );
    const [name, descriptor, version] = (runtime.descriptor ?? "").split(" · ");
    runtime.productConfig = {
      brandSystemVersion: "1.0.0-rc.1",
      name,
      descriptor,
      version,
      branding: runtime.attributes.branding ?? "native",
      profile: runtime.attributes.profile,
      density: runtime.attributes.density,
      locale: runtime.attributes.locale ?? runtime.attributes.lang,
      theme: runtime.attributes.theme,
      sidebar: runtime.attributes.sidebar,
      navigation: routes,
    };
    runtime.browser = "Microsoft Edge " + browser.version();
    runtime.locations = routes.map((item) => item.href);
    if (dist) {
      const standard = await import(
        pathToFileURL(path.resolve(kit, "standard.mjs")).href
      );
      runtime.bundleSha256 = standard.digestTree(path.resolve(dist));
    }
    for (const theme of ["light", "dark"]) {
      await page.evaluate(
        (theme) => localStorage.setItem("reip-ui-theme", theme),
        theme,
      );
      await page.goto(origin + "/", { waitUntil: "domcontentloaded" });
      audit.themes.push(
        await page.evaluate(
          async ({ theme, roles }) => {
            const fontsStart = performance.now();
            await document.fonts.ready;
            const fontsMs = Math.round(performance.now() - fontsStart);
            const body = document.documentElement;
            const css = getComputedStyle(body);
            const names = Array.from(document.fonts).map((font) => font.family);
            const mismatches = roles
              .filter(
                ({ alias, canonical }) =>
                  !css.getPropertyValue(canonical).trim() ||
                  css.getPropertyValue(alias).trim() !==
                    css.getPropertyValue(canonical).trim(),
              )
              .map(({ alias }) => alias);
            function rgb(property) {
              const el = document.createElement("span");
              el.style.color = "var(" + property + ")";
              document.body.append(el);
              const color = getComputedStyle(el).color;
              el.remove();
              return color
                .match(/^rgb\((\d+), (\d+), (\d+)\)$/)
                ?.slice(1)
                .map(Number);
            }
            function contrast(a, b) {
              const lum = (channels) =>
                channels
                  .map((c) => c / 255)
                  .map((c) =>
                    c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4,
                  )
                  .reduce(
                    (total, c, i) => total + c * [0.2126, 0.7152, 0.0722][i],
                    0,
                  );
              const [x, y] = [rgb(a), rgb(b)];
              if (!x || !y) return null;
              const [l, r] = [lum(x), lum(y)];
              return Number(
                ((Math.max(l, r) + 0.05) / (Math.min(l, r) + 0.05)).toFixed(2),
              );
            }
            const pairs = [
              ["--text", "--canvas"],
              ["--muted", "--surface"],
              ["--accent-dark", "--surface"],
              ["--viz-axis", "--surface"],
              ["--viz-outline", "--surface"],
              ["--on-action", "--accent"],
              ["--focus", "--surface"],
            ];
            return {
              mode: theme,
              actual: body.dataset.theme,
              roleCount: roles.length,
              mismatches,
              fontsMs,
              font:
                names.some((name) => /manrope/i.test(name)) &&
                document.fonts.check("16px Manrope", "Апартамент"),
              reducedMotionMs: css.getPropertyValue("--motion-quick").trim(),
              contrast: pairs.map(([a, b]) => ({
                a,
                b,
                ratio: contrast(a, b),
              })),
            };
          },
          { theme, roles },
        ),
      );
      if (process.env.REIP_BRAND_ONLY === "1") continue;
      for (const route of routes) {
        const start = Date.now();
        const response = await page.goto(origin + route.href, {
          waitUntil: "domcontentloaded",
        });
        await page.locator("main h1").waitFor();
        assert.equal(response.status(), 200);
        await page.evaluate(
          () =>
            new Promise((resolve) =>
              requestAnimationFrame(() => requestAnimationFrame(resolve)),
            ),
        );
        await page.waitForFunction(
          () =>
            ![
              ...document.querySelectorAll("main .notice, main [role=status]"),
            ].some(
              (node) =>
                /^Загружаем\s+(?:данные|конструктор|лабораторию|каталог|мониторинг|документы|карту|графики)/.test(
                  node.textContent.trim(),
                ) && node.getClientRects().length > 0,
            ),
          undefined,
          { timeout: 12000 },
        );
        await page.evaluate(() => document.fonts.ready);
        audit.timings.push({
          route: route.id,
          theme,
          settledMs: Date.now() - start,
        });
        for (const width of widths) {
          await page.setViewportSize({ width, height: 960 });
          const layout = {
            route: route.id,
            theme,
            ...(await measure(page, width)),
          };
          audit.layouts.push(layout);
          if ([320, 768, 1440].includes(width)) {
            const file = theme + "-" + width + "-" + route.id + ".png";
            await page.screenshot({
              path: path.join(screenshots, file),
              animations: "disabled",
            });
            audit.screens.push({ file, route: route.href, width, theme });
          }
        }
        await page.setViewportSize({ width: 1440, height: 960 });
        await analysis(page, route.id, theme);
        console.log(
          theme,
          route.id,
          audit.axe
            .at(-1)
            .violations.map((check) => check.id)
            .join(","),
        );
        save("browser.json", audit);
      }
    }
    runtime.themes = audit.themes;
    runtime.runtimeErrors = audit.errors.length;
    runtime.noExternal = outside.size === 0;
    runtime.externalOrigins = [...outside];
    save("runtime.json", runtime);
    save("browser.json", audit);
  } finally {
    await browser.close();
  }
})().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});

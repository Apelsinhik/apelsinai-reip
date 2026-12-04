import { expect, test } from "@playwright/test";

test("switches passport presentation and rechecks export permission", async ({
  page,
}) => {
  await page.goto("/research/passports");
  const isNative = await page.locator("html").getAttribute("data-reip-edition");
  const registry = await page.request.get(
    "/api/v1/research/reports?kind=passport",
  );
  expect(registry.ok()).toBeTruthy();
  const land = (await registry.json()).items.find(
    (item: { identity?: { property_type: string } }) =>
      item.identity?.property_type === "land_parcel",
  );
  expect(land).toBeTruthy();
  const route = "/api/v1/research/reports/versions/" + land.id + "/export/";
  const original = await page.request.get(route + "json");
  expect(original.ok()).toBeTruthy();
  const canonical = await original.json();
  await page.goto(
    "/research/passports?print=" + land.id + "&presentation=native",
  );
  if (isNative !== "native") {
    await expect(
      page
        .frameLocator('iframe[title="Аналитический документ"]')
        .getByRole("heading", { level: 1 }),
    ).toContainText(canonical.document.title);
    return;
  }
  const frame = page.frameLocator(
    'iframe[title="Аналитический документ · локальное оформление"]',
  );
  const manifest = async () =>
    frame
      .locator("#reip-export-manifest")
      .evaluate((item: HTMLTemplateElement) =>
        JSON.parse(item.content.textContent ?? "{}"),
      );
  await expect(frame.locator("html")).toHaveAttribute(
    "data-print-profile",
    "executive",
  );
  expect((await manifest()).source_content_sha256).toBe(canonical.sha256);
  await page.getByLabel("Профиль паспорта").selectOption("full");
  await expect(frame.locator("html")).toHaveAttribute(
    "data-print-profile",
    "full",
  );
  expect((await manifest()).included_sections).toHaveLength(
    canonical.document.sections.length,
  );
  await page.getByLabel("Профиль паспорта").selectOption("custom");
  await page
    .getByRole("checkbox", { name: "Пространственные характеристики" })
    .uncheck();
  await expect(frame.locator("html")).toHaveAttribute(
    "data-print-profile",
    "custom",
  );
  await expect
    .poll(async () => (await manifest()).included_sections)
    .not.toContain("gis");
  expect((await manifest()).source_version).toBe(canonical.version);
  for (const heading of [
    "Идентичность",
    "Источники и разрешения",
    "Ограничения",
    "Манифест представления",
  ]) {
    await expect(
      frame.getByRole("heading", { name: heading, exact: true }),
    ).toBeVisible();
  }
  await page.route("**/export/json", (entry) =>
    entry.fulfill({ status: 403, body: "{}" }),
  );
  await page.getByRole("button", { name: "Скачать фирменный HTML" }).click();
  await expect(page.getByRole("alert")).toContainText("Экспорт ограничен");
  await expect(page.locator("iframe")).toHaveCount(0);
});

test("keeps chart data and current series when changing theme", async ({
  page,
}) => {
  await page.goto(
    "/research/monitoring?series=phase09-synthetic&from=2025-01-01&to=2025-04-30",
  );
  await page.getByRole("button", { name: "Рассчитать динамику" }).click();
  const table = page.getByRole("region", {
    name: "Результаты расчёта по периодам",
  });
  await expect(table).toContainText(/6\s900\s000/);
  await expect(
    table.getByRole("cell", { name: /6\s900\s000/ }).first(),
  ).toHaveCSS("white-space", "nowrap");
  const before = await table.innerText();
  await expect(
    page
      .getByRole("img", { name: "Медианные цены предложения" })
      .locator("canvas"),
  ).toBeVisible();
  await page.getByRole("button", { name: "Включить тёмную тему" }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(
    page
      .getByRole("img", { name: "Медианные цены предложения" })
      .locator("canvas"),
  ).toBeVisible();
  expect(await table.innerText()).toBe(before);
  await page.setViewportSize({ width: 320, height: 800 });
  await expect
    .poll(() => page.evaluate(() => document.documentElement.scrollWidth))
    .toBeLessThanOrEqual(320);
  expect(
    await table.evaluate((element) => element.scrollWidth),
  ).toBeGreaterThan(320);
});

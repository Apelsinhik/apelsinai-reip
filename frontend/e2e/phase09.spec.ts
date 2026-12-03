import { expect, test } from "@playwright/test";

test("renders calculated periods and exports a saved passport", async ({
  page,
}) => {
  const snapshots = await page.request.get(
    "/api/v1/research/monitoring/snapshots",
  );
  test.skip(
    !snapshots.ok() ||
      !(await snapshots.json()).items.some(
        (row: { series: string }) => row.series === "phase09-synthetic",
      ),
    "Requires the authored Phase 09 observation series",
  );
  await page.goto(
    "/research/monitoring?series=phase09-synthetic&from=2025-01-01&to=2025-04-30",
  );
  await page.getByLabel("Начало базового интервала").fill("2025-01-01");
  await page
    .getByLabel("Начало второго интервала для карты")
    .fill("2025-04-01");
  await page.getByRole("button", { name: "Рассчитать динамику" }).click();
  const rows = page.getByRole("region", {
    name: "Результаты расчёта по периодам",
  });
  await expect(rows).toContainText(/6\s900\s000/);
  await expect(
    page.getByRole("img", { name: "Медианные цены предложения" }),
  ).toBeVisible();
  await page
    .getByLabel("Карта динамики пространственных ячеек")
    .scrollIntoViewIfNeeded();
  await expect(
    page.getByLabel("Карта динамики пространственных ячеек"),
  ).toHaveAttribute("data-map-ready", "true", { timeout: 12000 });
  await page.getByRole("button", { name: "История объявлений" }).click();
  await page
    .getByRole("combobox", { name: "Объявление", exact: true })
    .selectOption({ label: "apt-7 · Изменилось" });
  await expect(
    page.getByRole("region", { name: "Изменения объявления" }),
  ).toContainText("Появилось снова");

  const saved = await page.request.get(
    "/api/v1/research/reports?kind=passport",
  );
  const land = (await saved.json()).items.find(
    (item: { identity: { property_type: string } }) =>
      item.identity.property_type === "land_parcel",
  );
  expect(land).toBeTruthy();
  await page.goto("/research/passports?document=" + land.id);
  await expect(
    page.getByRole("heading", { name: /Паспорт земельного участка/ }),
  ).toBeVisible();
  await expect(page.getByText("Цена за сотку", { exact: true })).toBeVisible();
  const html = await page.request.get(
    "/api/v1/research/reports/versions/" + land.id + "/export/html",
  );
  expect(html.ok()).toBeTruthy();
  expect(await html.text()).toContain("выписку ЕГРН");
});

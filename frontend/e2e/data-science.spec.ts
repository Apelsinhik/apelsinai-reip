import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";

test("creates a feature dataset and opens a persisted ML result", async ({
  page,
}) => {
  test.setTimeout(65_000);
  const run = randomUUID().slice(0, 8);
  const formulaId = "f_test_area_" + run;
  const input = [
    "source_listing_id;property_type;price;area;rooms;built_year;currency",
  ];
  for (let i = 0; i < 48; i++) {
    const area = 34 + i;
    input.push(
      "SYN-ML-" +
        run +
        "-" +
        i +
        ";apartment;" +
        (2_000_000 + area * 80_000 + (i % 3) * 10000) +
        ";" +
        area +
        ";" +
        (1 + (i % 3)) +
        ";" +
        (1970 + i) +
        ";RUB",
    );
  }
  await page.goto("/research/sources");
  await page.getByLabel("Выберите CSV-файл").setInputFiles({
    name: "playwright-ml-synthetic.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(input.join("\n")),
  });
  await page
    .getByRole("checkbox", { name: /CSV содержит только синтетические данные/ })
    .check();
  await page.getByRole("button", { name: "Предпросмотр", exact: true }).click();
  await page
    .getByLabel("Название набора")
    .fill("Playwright · учебный ML " + run);
  await page
    .getByRole("button", { name: "Запустить импорт", exact: true })
    .click();
  await expect(page.getByText("Импорт завершён", { exact: true })).toBeVisible({
    timeout: 20_000,
  });
  await page.getByRole("link", { name: "Открыть версию" }).click();
  const version = new URL(page.url()).searchParams.get("version");
  expect(version).toBeTruthy();
  await page.goto("/research/features?version=" + version);
  await page.getByLabel("Идентификатор", { exact: true }).fill(formulaId);
  await page.getByLabel("Название", { exact: true }).fill("Двойная площадь");
  await page.getByLabel("Формула", { exact: true }).fill("area_m2 * 2");
  await page.getByRole("button", { name: "Проверить формулу" }).click();
  await expect(
    page.getByText(new RegExp(formulaId + " .*первые значения")),
  ).toBeVisible();
  await page.getByRole("button", { name: "Сохранить версию формулы" }).click();
  await page
    .getByRole("checkbox", { name: formulaId + " v1", exact: true })
    .check();
  await page.getByRole("button", { name: "Создать Feature Dataset" }).click();
  await expect(page.getByText(/SHA-256 манифеста/)).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Матрица признаков" }),
  ).toContainText(formulaId);
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Скачать JSON" }).click();
  expect((await download).suggestedFilename()).toMatch(
    /^reip-features-.+\.json$/,
  );
  await page.getByRole("link", { name: "В Machine Learning Lab" }).click();
  await page.getByRole("button", { name: "Запустить эксперимент" }).click();
  await expect(
    page.getByRole("heading", { name: "Метрики цены предложения" }),
  ).toBeVisible({ timeout: 30_000 });
  await expect(
    page.getByRole("region", { name: "Метрики и DummyRegressor" }),
  ).toContainText("Ridge Regression");
  await page.reload();
  await page
    .getByRole("button", { name: /^Открыть [\da-f]{8}$/ })
    .first()
    .click();
  await expect(
    page.getByRole("heading", { name: "Метрики цены предложения" }),
  ).toBeVisible();
});

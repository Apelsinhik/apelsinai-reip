import { Buffer } from "node:buffer";
import { expect, test } from "@playwright/test";

test("imports a synthetic CSV and opens registry, quality and calculated analytics", async ({
  page,
}, testInfo) => {
  const local = new Set([new URL(testInfo.project.use.baseURL!).origin]);
  const external: string[] = [];
  const runtimeErrors: string[] = [];
  page.on("request", (request) => {
    if (!local.has(new URL(request.url()).origin)) external.push(request.url());
  });
  page.on("pageerror", (error) => runtimeErrors.push(error.message));

  const run = Date.now();
  const dataset = `Синтетика Playwright ${run}`;
  const csv = [
    "amount;size;rooms;description;category;currency",
    `2000000;40;1;"Синтетическое описание ${run}\nВторая строка";квартира;RUB`,
    "4000000;80;2;Вторая тестовая запись;квартира;RUB",
    "-1;45;1;Некорректная цена;квартира;RUB",
  ].join("\n");

  await page.goto("/research/sources");
  await page.getByLabel("Выберите CSV-файл").setInputFiles({
    name: "synthetic-playwright.csv",
    mimeType: "text/csv",
    buffer: Buffer.from(csv),
  });
  const preview = page.getByRole("button", {
    name: "Предпросмотр",
    exact: true,
  });
  await expect(preview).toBeDisabled();
  await page
    .getByRole("checkbox", { name: /CSV содержит только синтетические данные/ })
    .check();
  await preview.click();
  await expect(
    page.getByRole("heading", { name: "Предпросмотр CSV" }),
  ).toBeVisible();
  await expect(
    page.getByText(`Синтетическое описание ${run} Вторая строка`),
  ).toBeVisible();
  await page.getByLabel("Название набора").fill(dataset);
  await page.getByLabel("Цена, ₽").selectOption("amount");
  await page
    .getByRole("combobox", { name: "Площадь, м²", exact: true })
    .selectOption("size");
  await page
    .getByRole("button", { name: "Запустить импорт", exact: true })
    .click();
  await expect(page.getByText("Импорт завершён", { exact: true })).toBeVisible({
    timeout: 18_000,
  });
  await page.getByRole("link", { name: "Открыть версию" }).click();
  await expect(
    page.getByRole("heading", { name: dataset, exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Структура данных" }),
  ).toBeVisible();

  await page.getByRole("link", { name: "Открыть реестр" }).click();
  await page.getByRole("button", { name: "Строка 1", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Нормализованные значения" }),
  ).toBeVisible();
  await expect(
    page.getByText(`Синтетическое описание ${run} Вторая строка`),
  ).toHaveCount(2);
  await page.getByText("Происхождение атрибутов", { exact: true }).click();
  await expect(
    page.getByRole("table", { name: "Происхождение полей" }),
  ).toBeVisible();
  await page.getByLabel("Статус качества").selectOption("quarantined");
  await expect(
    page.getByRole("button", { name: "Строка 3", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Строка 1", exact: true }),
  ).toHaveCount(0);

  const navigation = page.getByRole("navigation", {
    name: "Основная навигация",
  });
  await navigation.getByRole("link", { name: "Качество данных" }).click();
  await expect(
    page.getByText(/Баланс подтверждён.*Входных записей 3/),
  ).toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath("data-quality.png"),
    fullPage: true,
  });

  await navigation.getByRole("link", { name: "Аналитика рынка" }).click();
  await expect(
    page
      .getByText("Средняя цена предложения", { exact: true })
      .locator("..")
      .locator("dd"),
  ).toHaveText(/3\s000\s000\s₽/);
  await expect(
    page
      .getByText("Средняя цена за м²", { exact: true })
      .locator("..")
      .locator("dd"),
  ).toHaveText(/50\s000\s₽/);
  await expect(page.locator(".chart canvas")).toHaveCount(3);
  await page.screenshot({
    path: testInfo.outputPath("market-analytics.png"),
    fullPage: true,
  });

  await page.setViewportSize({ width: 390, height: 844 });
  await expect(
    page.getByRole("heading", { name: "Аналитика рынка", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  expect(external).toEqual([]);
  expect(runtimeErrors).toEqual([]);
});

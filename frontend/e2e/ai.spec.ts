import { Buffer } from "node:buffer";
import { expect, test } from "@playwright/test";

test("reviews competing AI evidence and reopens the persisted decision", async ({
  page,
}, testInfo) => {
  const allowedOrigin = new URL(testInfo.project.use.baseURL!).origin;
  const external: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).origin !== allowedOrigin)
      external.push(request.url());
  });
  const fixture = [
    "price;area;category;description",
    "5000000;42;квартира;Дом построен в 1974 году, по другим сведениям — в 1978 году. Потолок 275 см.",
    "6000000;56;квартира;Санузел с раздельными помещениями для ванной и туалета. Потолок 280 см.",
    "7000000;62;квартира;",
  ].join("\n");
  await page.goto("/research/sources");
  await page.getByLabel("Выберите CSV-файл").setInputFiles({
    name: "synthetic-ai-review-" + Date.now() + ".csv",
    mimeType: "text/csv",
    buffer: Buffer.from(fixture),
  });
  await page
    .getByRole("checkbox", { name: /CSV содержит только синтетические данные/ })
    .check();
  await page.getByRole("button", { name: "Предпросмотр", exact: true }).click();
  await page
    .getByLabel("Название набора")
    .fill("Синтетика · сценарий AI Enrichment");
  await page.getByLabel("Цена, ₽").selectOption("price");
  await page
    .getByRole("combobox", { name: "Площадь, м²", exact: true })
    .selectOption("area");
  await page
    .getByRole("button", { name: "Запустить импорт", exact: true })
    .click();
  await expect(page.getByText("Импорт завершён", { exact: true })).toBeVisible({
    timeout: 16000,
  });
  await page.getByRole("link", { name: "Открыть версию" }).click();
  const version = new URL(page.url()).searchParams.get("version");
  expect(version).toBeTruthy();
  await page.goto("/research/ai?version=" + version);
  await page.getByLabel("Строки источника").fill("1,3");
  await page.getByRole("button", { name: "Запустить анализ" }).click();
  await expect(
    page.getByText(/Анализ завершён · 2\/2 · Вызовы LLM: 0/),
  ).toBeVisible();
  await expect(
    page.getByText("У записи нет описания. Анализ пропущен."),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Год постройки · 1978" }),
  ).toBeVisible();
  await expect(page.locator("mark").filter({ hasText: "1974" })).toBeVisible();
  await expect(page.locator("mark").filter({ hasText: "1978" })).toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath("ai-enrichment-conflict.png"),
    fullPage: true,
  });
  const year = page.getByRole("article").filter({
    has: page.getByRole("heading", { name: "Год постройки · 1974" }),
  });
  await expect(
    year.getByRole("button", { name: "Подтвердить" }),
  ).toBeDisabled();
  await year
    .getByLabel("Основание решения")
    .fill("Проверка синтетического доказательства");
  await year.getByRole("button", { name: "Подтвердить" }).click();
  await expect(
    year.getByText("Выбрано оператором · 1974", { exact: true }),
  ).toBeVisible();
  await page.goto("/research/listings?version=" + version);
  await page.getByRole("button", { name: "Строка 1", exact: true }).click();
  await page.getByText("Характеристики из описания", { exact: true }).click();
  await expect(
    page.getByText("Год постройки · 1974 · Выбрано оператором"),
  ).toBeVisible();
  await page.screenshot({
    path: testInfo.outputPath("ai-enrichment-reviewed-record.png"),
    fullPage: true,
  });
  await page.goto("/research/ai?version=" + version + "&row=2");
  await page.getByLabel("Режим обработки").selectOption("enhanced");
  await page.getByRole("button", { name: "Запустить анализ" }).click();
  await expect(page.getByText(/Локальная Qwen недоступна/)).toBeVisible({
    timeout: 15000,
  });
  await expect(
    page.getByRole("heading", { name: "Высота потолка · 2.8" }),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth),
  ).toBeLessThanOrEqual(390);
  expect(external).toEqual([]);
});

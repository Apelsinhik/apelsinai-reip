import { Buffer } from "node:buffer";
import { expect, test } from "@playwright/test";

test("indexes with local E5 and applies structural filters before ranking", async ({
  page,
}) => {
  test.setTimeout(90_000);
  const runtime = await page.request.get("/api/v1/research/semantic/model");
  const profile = await runtime.json();
  test.skip(
    profile.status !== "configured",
    "Requires the approved local E5 runtime",
  );
  const fixture = [
    "price;area;rooms;category;description;region",
    "5000000;49;2;квартира;До метро пешком семь минут.;Синтетический Север",
    "6000000;50;2;квартира;Пеший путь к метро занимает семь минут.;Синтетический Север",
    "8000000;77;3;квартира;До метро семь минут на машине.;Синтетический Юг",
    "4000000;43;2;квартира;;",
  ].join("\n");
  await page.goto("/research/sources");
  await page.getByLabel("Выберите CSV-файл").setInputFiles({
    name: "semantic-synthetic-" + Date.now() + ".csv",
    mimeType: "text/csv",
    buffer: Buffer.from(fixture),
  });
  await page
    .getByRole("checkbox", { name: /CSV содержит только синтетические данные/ })
    .check();
  await page.getByRole("button", { name: "Предпросмотр", exact: true }).click();
  await page
    .getByLabel("Название набора")
    .fill("Синтетика · Семантический поиск");
  await page.getByLabel("Цена, ₽").selectOption("price");
  await page
    .getByRole("combobox", { name: "Площадь, м²", exact: true })
    .selectOption("area");
  await page
    .getByRole("button", { name: "Запустить импорт", exact: true })
    .click();
  await expect(page.getByText("Импорт завершён", { exact: true })).toBeVisible({
    timeout: 18_000,
  });
  await page.getByRole("link", { name: "Открыть версию" }).click();
  const version = new URL(page.url()).searchParams.get("version");
  expect(version).toBeTruthy();
  await page.goto("/research/semantic?version=" + version);
  await page.getByRole("button", { name: "Построить индекс" }).click();
  await expect(page.getByText(/Индекс готов · 3 из 200/)).toBeVisible({
    timeout: 45_000,
  });
  await page
    .getByLabel("Поисковый запрос")
    .fill("До станции метро близко пешком");
  await page.getByLabel("Цена до, ₽").fill("5500000");
  await page
    .getByRole("combobox", { name: "Регион", exact: true })
    .selectOption("Синтетический Север");
  await page.getByRole("button", { name: "Найти", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Строка 1", exact: true }),
  ).toBeVisible({ timeout: 45_000 });
  await expect(
    page.getByRole("heading", { name: "Строка 2", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("link", { name: "Открыть запись" }).click();
  await expect(
    page.getByRole("heading", { name: /Строка источника № 1/ }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Найти похожие объявления" }).click();
  await expect(page.getByLabel("Номер строки для сравнения")).toHaveValue("1");
  await page
    .getByRole("combobox", { name: "Сценарий", exact: true })
    .selectOption("analogs");
  await page.getByRole("button", { name: "Найти похожие" }).click();
  await expect(
    page.getByRole("heading", { name: "Строка 2", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Строка 3", exact: true }),
  ).toHaveCount(0);
});

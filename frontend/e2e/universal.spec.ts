import path from "node:path";
import { expect, test } from "@playwright/test";

test("imports a mixed dataset and separates catalogue and market segments", async ({
  page,
}) => {
  await page.goto("/research/sources");
  await page
    .getByLabel("Выберите CSV-файл")
    .setInputFiles(
      path.resolve("../tests/fixtures/synthetic/phase06_mixed.csv"),
    );
  await page
    .getByRole("checkbox", { name: /CSV содержит только синтетические данные/ })
    .check();
  await page.getByRole("button", { name: "Предпросмотр", exact: true }).click();
  await page
    .getByLabel("Название набора")
    .fill(`Синтетика · общий реестр ${Date.now()}`);
  await page
    .getByRole("button", { name: "Запустить импорт", exact: true })
    .click();
  await expect(page.getByText("Импорт завершён", { exact: true })).toBeVisible({
    timeout: 18_000,
  });
  await page.getByRole("link", { name: "Открыть версию" }).click();
  const version = new URL(page.url()).searchParams.get("version");
  expect(version).toBeTruthy();
  await page.getByRole("link", { name: "Открыть реестр" }).click();
  await page
    .getByRole("combobox", { name: "Тип недвижимости", exact: true })
    .selectOption("land_parcel");
  await expect(
    page.getByRole("button", { name: "Строка 3", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Строка 2", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Строка 3", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Кадастровые упоминания", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Формат проверен", { exact: true }),
  ).toBeVisible();
  await page.goto(`/research/analytics?version=${version}`);
  await expect(
    page.getByText("Выберите тип недвижимости для сравнения цен и площадей.", {
      exact: true,
    }),
  ).toBeVisible();
  await page
    .getByRole("combobox", { name: "Тип недвижимости", exact: true })
    .selectOption("land_parcel");
  await expect(
    page.getByText("Медианная цена за сотку", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", {
      name: "Распределение площадей, сотки",
      exact: true,
    }),
  ).toBeVisible();
  await page
    .getByRole("combobox", { name: "Тип недвижимости", exact: true })
    .selectOption("residential_house");
  await expect(
    page.getByRole("heading", { name: "Материал стен", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", {
      name: "Площади участков при домах, сотки",
      exact: true,
    }),
  ).toBeVisible();
});

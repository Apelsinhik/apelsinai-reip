import { randomUUID } from "node:crypto";
import { expect, test } from "@playwright/test";

test("creates, calculates and versions a mathematical model through the browser", async ({
  page,
}) => {
  test.setTimeout(80_000);
  page.setDefaultTimeout(12_000);
  const suffix = randomUUID().slice(0, 8);
  const root = "/api/v1/research";
  const csv =
    "source_listing_id;property_type;price;area;currency\nSYN-MATH-" +
    suffix +
    ";apartment;5700000;60;RUB\n";
  const preview = await page.request.post(root + "/uploads/preview", {
    multipart: {
      synthetic: "true",
      file: {
        name: "math-ui.csv",
        mimeType: "text/csv",
        buffer: Buffer.from(csv),
      },
    },
  });
  expect(preview.ok()).toBeTruthy();
  const uploaded = await preview.json();
  const queued = await page.request.post(root + "/imports", {
    data: {
      name: "Math UI " + suffix,
      upload_id: uploaded.upload_id,
      mapping: uploaded.suggested_mapping,
      property_profile: {},
    },
  });
  expect(queued.ok()).toBeTruthy();
  const { job_id, dataset_version_id } = await queued.json();
  await expect
    .poll(
      async () =>
        (await (await page.request.get(root + "/imports/" + job_id)).json())
          .status,
      { timeout: 20000 },
    )
    .toBe("committed");
  const feature = await page.request.post(root + "/features/datasets", {
    data: {
      dataset_version_id,
      property_type: "apartment",
      feature_ids: ["area_m2", "offer_price"],
    },
  });
  expect(feature.ok()).toBeTruthy();
  const featureId = (await feature.json()).id;

  await page.goto("/research/math?feature=" + featureId);
  await page.getByLabel("Название модели").fill("Учебный индекс " + suffix);
  await page
    .getByRole("combobox", { name: "Тип модели", exact: true })
    .selectOption("weighted_index");
  await page.getByRole("checkbox", { name: "area_m2", exact: true }).check();
  await page.getByRole("button", { name: "Добавить фактор" }).click();
  await page.getByRole("button", { name: "Проверить модель" }).click();
  await expect(
    page.getByRole("region", { name: "Строки предпросмотра" }),
  ).toContainText("0,6");
  await page
    .getByRole("button", { name: "Сохранить модель", exact: true })
    .click();
  await page
    .getByRole("button", { name: "Рассчитать модель", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Результаты расчёта" }),
  ).toBeVisible({ timeout: 25000 });
  await page.getByRole("button", { name: "Строка 1", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "Вклад факторов" }),
  ).toContainText("0,6");
  await page
    .getByRole("button", { name: "Scenario Analytics", exact: true })
    .click();
  await page.getByLabel("Название сценария").fill("Контроль");
  await page
    .getByRole("button", { name: "Сохранить сценарий", exact: true })
    .click();
  await expect(
    page.getByRole("region", { name: "Реестр сценариев" }),
  ).toContainText("Контроль");
  await page
    .getByRole("combobox", { name: "Вид сценария" })
    .selectOption("alternative");
  await page.getByLabel("Название сценария").fill("Альтернатива");
  await page
    .getByLabel("Изменения сценария JSON")
    .fill('{"inputs":{"area_m2":80}}');
  await page
    .getByRole("button", { name: "Сохранить сценарий", exact: true })
    .click();
  await page.getByRole("button", { name: "Выполнить сравнение" }).click();
  await expect(
    page.getByRole("region", { name: "Таблица сравнения" }),
  ).toContainText("0,2", { timeout: 25000 });
  await expect(
    page.getByRole("heading", { name: "Результаты альтернативы" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Sensitivity Analysis", exact: true })
    .click();
  await page.getByRole("button", { name: "Добавить диапазон" }).click();
  await page
    .getByRole("combobox", { name: "Вид параметра" })
    .selectOption("inputs");
  await page.getByLabel("Идентификатор параметра").fill("area_m2");
  await page.getByLabel("Минимум", { exact: true }).fill("40");
  await page.getByLabel("Максимум", { exact: true }).fill("80");
  await page.getByLabel("Шаг", { exact: true }).fill("20");
  await page
    .getByRole("button", { name: "Рассчитать чувствительность" })
    .click();
  await expect(
    page.getByRole("region", { name: "Ранг чувствительности" }),
  ).toContainText("0,2", { timeout: 25000 });
  await page.getByRole("button", { name: "Новая версия", exact: true }).click();
  await page
    .getByRole("button", { name: "Сохранить новую версию", exact: true })
    .click();
  await expect(
    page.getByRole("combobox", { name: "Открыть версию модели" }),
  ).toContainText("v2");
  await expect(
    page.getByRole("combobox", { name: "Открыть версию модели" }),
  ).toContainText("v1");
});

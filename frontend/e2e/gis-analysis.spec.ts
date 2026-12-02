import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";

test("catalogues local layers, records cadastral decisions and renders fully computed heatmap cells", async ({
  page,
}) => {
  test.setTimeout(90_000);
  const base = "/api/v1/research";
  const status = await page.request.get(base + "/gis/v1/status");
  test.skip(
    !status.ok() || (await status.json()).status !== "ready",
    "Requires real PostGIS",
  );
  const fixture = (name: string) =>
    path.resolve("../tests/fixtures/synthetic", name);
  const upload = await page.request.post(base + "/uploads/preview", {
    multipart: {
      synthetic: "true",
      file: {
        name: "analysis-" + Date.now() + ".csv",
        mimeType: "text/csv",
        buffer: fs.readFileSync(fixture("phase07_map.csv")),
      },
    },
  });
  expect(upload.ok()).toBeTruthy();
  const preview = await upload.json();
  const imported = await page.request.post(base + "/imports", {
    data: {
      name: "Контроль GIS Studio",
      upload_id: preview.upload_id,
      mapping: preview.suggested_mapping,
      property_profile: {},
    },
  });
  expect(imported.ok()).toBeTruthy();
  const { job_id, dataset_version_id: version } = await imported.json();
  await expect
    .poll(
      async () =>
        (await (await page.request.get(base + "/imports/" + job_id)).json())
          .status,
    )
    .toBe("committed");
  const endpoint = base + "/gis/v1/datasets/" + version;
  const uploadLayer = async (
    filename: string,
    name: string,
    category: string,
  ) => {
    const reply = await page.request.post(endpoint + "/layers", {
      data: {
        name,
        category,
        source_reference: "Учебная фикстура REIP",
        license_note: "Локальное синтетическое использование",
        observed_on: "2026-12-02",
        accuracy: "учебная",
        synthetic: true,
        allow_local: true,
        document: JSON.parse(fs.readFileSync(fixture(filename), "utf8")),
      },
    });
    expect(reply.ok()).toBeTruthy();
    return (await reply.json()).id as string;
  };
  const baseLayer = await uploadLayer(
    "phase074_base.geojson",
    "Учебная основа",
    "base",
  );
  await uploadLayer(
    "phase074_cadastral.geojson",
    "Учебный кадастр",
    "cadastral",
  );
  const errors: string[] = [];
  const external: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => {
    if (new URL(request.url()).hostname !== "127.0.0.1")
      external.push(request.url());
  });
  await page.goto("/research/gis?version=" + version);
  await page
    .getByRole("checkbox", { name: "Учебная основа · версия 1" })
    .check();
  await page
    .getByRole("checkbox", { name: "Учебный кадастр · версия 1" })
    .check();
  const switchOrder = page
    .getByRole("button", { name: "Выше", exact: true })
    .last();
  await switchOrder.click();
  await expect(
    page.getByRole("slider", { name: "Прозрачность", exact: true }),
  ).toHaveCount(2);
  await page.getByText("Метаданные слоя", { exact: true }).first().click();
  await expect(
    page
      .getByText("Геометрия проверена", { exact: true })
      .filter({ visible: true }),
  ).toBeVisible();
  await page.getByRole("spinbutton", { name: "Строка объявления" }).fill("2");
  await page.getByRole("button", { name: "Найти кандидатов" }).click();
  await expect(
    page.getByRole("heading", { name: "Кандидаты · 3" }),
  ).toBeVisible();
  await page
    .getByRole("combobox", { name: "Кандидат", exact: true })
    .selectOption({ label: "00:99:0123456:11 · Учебная фикстура REIP" });
  await page.getByLabel("Дата сверки").fill("2026-12-02");
  await page.getByLabel("Источник сверки").fill("Учебная выписка");
  await page
    .getByLabel("Доказательство")
    .fill("Учебное доказательство кадастровой сверки");
  await page.getByRole("button", { name: "Сохранить решение" }).click();
  await expect(
    page.getByText(/00:99:0123456:11 · Внешняя сверка выполнена/),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Heatmap Studio", exact: true })
    .click();
  const map = page.getByRole("region", {
    name: "Интерактивная карта недвижимости",
  });
  await expect(map).toHaveAttribute("data-map-ready", "true", {
    timeout: 20000,
  });
  await expect(
    page.getByText("6 в версии · 6 после фильтров · 3 с координатами", {
      exact: true,
    }),
  ).toBeVisible();
  await page.getByRole("combobox", { name: "Тип карты" }).selectOption("price");
  await page
    .getByRole("combobox", { name: "Сегмент карты" })
    .selectOption("land_parcel");
  await page
    .getByRole("combobox", { name: "Показатель цены" })
    .selectOption("land_sotka");
  await page.getByRole("button", { name: "Рассчитать карту" }).click();
  await expect(
    page.getByText("Недостаточно наблюдений", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("6 в версии · 1 после фильтров · 1 с координатами", {
      exact: true,
    }),
  ).toBeVisible();
  expect(
    (
      await page.request.post(endpoint + "/layers/" + baseLayer + "/revoke")
    ).ok(),
  ).toBeTruthy();
  expect(
    (
      await page.request.get(endpoint + "/layers/" + baseLayer + "/features")
    ).status(),
  ).toBe(404);
  expect(external).toEqual([]);
  expect(errors).toEqual([]);
});

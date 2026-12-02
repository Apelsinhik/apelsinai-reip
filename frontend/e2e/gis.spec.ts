import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";

test("draws local GIS, expands a cluster, filters property and imports a polygon", async ({
  page,
}) => {
  test.setTimeout(70_000);
  const status = await page.request.get("/api/v1/research/gis/v1/status");
  test.skip(
    !status.ok() || (await status.json()).status !== "ready",
    "Requires real PostGIS",
  );
  const external: string[] = [];
  const runtimeErrors: string[] = [];
  page.on("request", (request) => {
    if (new URL(request.url()).hostname !== "127.0.0.1")
      external.push(new URL(request.url()).hostname);
  });
  page.on("pageerror", (error) => runtimeErrors.push(error.message));
  const csv = fs.readFileSync(
    path.resolve("../tests/fixtures/synthetic/phase07_map.csv"),
  );
  const preview = await page.request.post("/api/v1/research/uploads/preview", {
    multipart: {
      synthetic: "true",
      file: {
        name: `gis-e2e-${Date.now()}.csv`,
        mimeType: "text/csv",
        buffer: csv,
      },
    },
  });
  expect(preview.ok()).toBeTruthy();
  const details = await preview.json();
  const imported = await page.request.post("/api/v1/research/imports", {
    data: {
      upload_id: details.upload_id,
      name: "Синтетика · GIS Edge",
      mapping: details.suggested_mapping,
      property_profile: {},
    },
  });
  expect(imported.ok()).toBeTruthy();
  const { job_id, dataset_version_id: version } = await imported.json();
  await expect
    .poll(
      async () =>
        (
          await (
            await page.request.get(`/api/v1/research/imports/${job_id}`)
          ).json()
        ).status,
    )
    .toBe("committed");
  await page.goto(`/research/gis?version=${version}`);
  await expect(page.getByRole("heading", { name: /GIS Studio/ })).toBeVisible();
  const map = page.getByRole("region", {
    name: "Интерактивная карта недвижимости",
  });
  await expect(map).toHaveAttribute("data-map-ready", "true", {
    timeout: 20_000,
  });
  await expect(map.locator("canvas.maplibregl-canvas")).toBeVisible();
  const cluster = page
    .getByRole("button", { name: /Кластер: [23] объявлений/ })
    .first();
  await expect(cluster).toBeVisible({ timeout: 15_000 });
  const completion = page.waitForResponse(
    (response) =>
      response.ok() &&
      new URL(response.url()).pathname.endsWith(
        "/datasets/" + version + "/features",
      ) &&
      new URL(response.url()).searchParams.get("bbox") !== "-180,-90,180,90",
  );
  await cluster.click();
  await completion;
  await expect(async () => {
    if (await cluster.isVisible()) await cluster.click();
    await expect(cluster).toHaveCount(0, { timeout: 1500 });
  }).toPass({ timeout: 10000 });
  await page
    .getByRole("button", { name: "Сбросить область", exact: true })
    .click();
  await page
    .getByRole("combobox", { name: "Тип недвижимости", exact: true })
    .selectOption("land_parcel");
  await page
    .getByRole("button", { name: "Применить фильтры", exact: true })
    .click();
  await expect(
    page.getByRole("status").getByText(/Подходит 1.*показано 1/),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Вместить объекты", exact: true })
    .click();
  const canvas = map.locator("canvas.maplibregl-canvas");
  const bounds = await canvas.boundingBox();
  expect(bounds).toBeTruthy();
  await expect(async () => {
    await canvas.click({
      position: {
        x: Math.floor(bounds!.width / 2),
        y: Math.floor(bounds!.height / 2),
      },
    });
    await expect(map.locator(".maplibregl-popup")).toBeVisible({
      timeout: 1000,
    });
  }).toPass({ timeout: 5000 });
  await page.getByText("Объявления в области карты", { exact: true }).click();
  await page
    .getByRole("button", { name: /Объявление 3.*Земельные участки/ })
    .click();
  await expect(
    page.getByText("Цена предложения за сотку", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("00:99:0123456:8 · Формат проверен", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Открыть карточку реестра" }),
  ).toHaveAttribute("href", `/research/listings?version=${version}&row=3`);
  await page
    .getByText("Импортировать синтетический GeoJSON", { exact: true })
    .click();
  await page
    .getByLabel("Файл GeoJSON")
    .setInputFiles(
      path.resolve("../tests/fixtures/synthetic/phase07_overlay.geojson"),
    );
  await page.getByLabel("Название слоя").fill("Учебные контуры");
  await page.getByLabel("Источник слоя").fill("Синтетические примеры проекта");
  await page
    .getByLabel("Основание использования")
    .fill("Локальная учебная фикстура");
  await page
    .getByRole("checkbox", { name: /Подтверждаю синтетическое происхождение/ })
    .check();
  await page
    .getByRole("button", { name: "Импортировать слой", exact: true })
    .click();
  await expect(
    page.getByText("Слой версии 1 · геометрий 3", { exact: true }),
  ).toBeVisible();
  await page
    .getByRole("checkbox", { name: "Учебные контуры · версия 1" })
    .check();
  expect(external).toEqual([]);
  expect(runtimeErrors).toEqual([]);
});

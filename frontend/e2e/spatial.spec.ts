import fs from "node:fs";
import path from "node:path";
import { expect, test } from "@playwright/test";

test("renders real offline PMTiles and runs spatial selection and infrastructure analysis", async ({
  page,
}) => {
  test.setTimeout(90_000);
  const api = "/api/v1/research";
  const mapResponse = await page.request.get(api + "/basemaps");
  const catalogue = await mapResponse.json();
  const status = await page.request.get(api + "/gis/v1/status");
  test.skip(
    !status.ok() ||
      (await status.json()).status !== "ready" ||
      !catalogue.items.length,
    "Requires local Protomaps extract and PostGIS",
  );
  const base = catalogue.items[0];
  const requests: string[] = [];
  const tiles: number[] = [];
  const glyphs: string[] = [];
  const failures: string[] = [];
  await page.route("**/*", async (route) => {
    if (new URL(route.request().url()).hostname !== "127.0.0.1") {
      requests.push(route.request().url());
      await route.abort();
      return;
    }
    await route.continue();
  });
  page.on("response", (response) => {
    if (
      response.url().endsWith("/map.pmtiles") &&
      response.request().method() === "GET"
    )
      tiles.push(response.status());
    if (response.url().includes("/glyphs/") && response.ok())
      glyphs.push(response.url());
  });
  page.on("pageerror", (error) => failures.push(error.message));
  const fixture = (name: string) =>
    fs.readFileSync(path.resolve("../tests/fixtures/synthetic", name));
  const pre = await (
    await page.request.post(api + "/uploads/preview", {
      multipart: {
        synthetic: "true",
        file: {
          name: "gis-spatial-" + Date.now() + ".csv",
          mimeType: "text/csv",
          buffer: fixture("phase075_pilot.csv"),
        },
      },
    })
  ).json();
  const job = await (
    await page.request.post(api + "/imports", {
      data: {
        name: "Учебная офлайн карта",
        upload_id: pre.upload_id,
        mapping: pre.suggested_mapping,
        property_profile: {},
      },
    })
  ).json();
  await expect
    .poll(
      async () =>
        (await (await page.request.get(api + "/imports/" + job.job_id)).json())
          .status,
    )
    .toBe("committed");
  const version = job.dataset_version_id;
  const endpoint = api + "/gis/v1/datasets/" + version;
  for (const [suffix, name, category] of [
    ["infrastructure", "Синтетическая инфраструктура", "transport"],
    ["cadastral", "Учебный кадастр", "cadastral"],
  ]) {
    const saved = await page.request.post(endpoint + "/layers", {
      data: {
        name,
        category,
        synthetic: true,
        allow_local: true,
        source_reference: "Авторские синтетические данные",
        license_note: "Локальная демонстрация",
        observed_on: "2026-12-02",
        accuracy: "учебная",
        document: JSON.parse(
          fixture("phase075_" + suffix + ".geojson").toString("utf8"),
        ),
      },
    });
    expect(saved.ok()).toBeTruthy();
  }
  await page.goto("/research/gis?version=" + version + "&basemap=" + base.id);
  const map = page.getByRole("region", {
    name: "Интерактивная карта недвижимости",
  });
  await expect(map).toHaveAttribute("data-map-ready", "true", {
    timeout: 25000,
  });
  await expect(
    page.getByRole("link", { name: /OpenStreetMap contributors/ }),
  ).toBeVisible();
  await expect.poll(() => tiles.length).toBeGreaterThan(1);
  expect(tiles.every((code) => code === 206)).toBeTruthy();
  await expect
    .poll(() => glyphs.some((url) => url.endsWith("1024-1279.pbf")))
    .toBeTruthy();
  await expect(
    page.getByText(/Учебные объявления и кадастровые контуры/),
  ).toBeVisible();
  await page.getByRole("button", { name: "Приблизить", exact: true }).click();
  const area = map.locator("canvas.maplibregl-canvas");
  const bounds = await area.boundingBox();
  expect(bounds).toBeTruthy();
  await page.mouse.move(
    bounds!.x + bounds!.width / 2,
    bounds!.y + bounds!.height / 2,
  );
  await page.mouse.down();
  await page.mouse.move(
    bounds!.x + bounds!.width / 2 + 35,
    bounds!.y + bounds!.height / 2 + 10,
    { steps: 6 },
  );
  await page.mouse.up();
  await page
    .getByRole("checkbox", { name: "Учебный кадастр · версия 1" })
    .check();
  await page
    .getByRole("button", { name: "Пространственный анализ", exact: true })
    .click();
  const choice = page.getByRole("combobox", {
    name: "Режим пространственного анализа",
  });
  await choice.selectOption("circle");
  await page
    .getByRole("spinbutton", { name: "Строка объявления для анализа" })
    .fill("1");
  await page.getByRole("button", { name: "500 м", exact: true }).click();
  await page
    .getByRole("checkbox", { name: "Синтетическая инфраструктура · версия 1" })
    .check();
  await page
    .getByRole("button", { name: "Выполнить пространственный анализ" })
    .click();
  await expect(
    page.getByRole("heading", { name: "Статистика территории" }),
  ).toBeVisible();
  await expect(page.getByText("11 / 6", { exact: true })).toBeVisible();
  await choice.press("ArrowUp");
  await expect(choice).toHaveValue("polygon");
  const vertices = page.getByRole("textbox", {
    name: "Координаты вершин полигона",
    exact: true,
  });
  await expect(vertices).toHaveAccessibleDescription(/по одной вершине/);
  const calculate = page.getByRole("button", {
    name: "Выполнить пространственный анализ",
  });
  await vertices.fill("200, 59.916");
  await calculate.press("Enter");
  await expect(vertices).toHaveAttribute("aria-invalid", "true");
  await expect(
    page.getByRole("status").filter({ hasText: "Введите от 3" }),
  ).toBeVisible();
  await vertices.fill(
    "30.27, 59.916\n30.36, 59.916\n30.36, 59.965\n30.27, 59.965",
  );
  await expect(vertices).toHaveAttribute("aria-invalid", "false");
  const selection = page.waitForRequest(
    (request) =>
      request.method() === "POST" &&
      request.url().includes("/spatial/selection?"),
  );
  await calculate.press("Enter");
  expect((await selection).postDataJSON()).toMatchObject({
    mode: "polygon",
    rings: [
      [
        [30.27, 59.916],
        [30.36, 59.916],
        [30.36, 59.965],
        [30.27, 59.965],
        [30.27, 59.916],
      ],
    ],
  });
  await expect(
    page.getByRole("heading", { name: "Статистика территории" }),
  ).toBeVisible();
  await choice.selectOption("features");
  await page
    .getByRole("button", { name: "Выполнить пространственный анализ" })
    .click();
  await expect(
    page.getByText("distance_to_metro_m", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Скачать признаки JSON" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Heatmap Studio", exact: true })
    .click();
  await expect(map).toHaveAttribute("data-map-ready", "true", {
    timeout: 25000,
  });
  await expect(
    page.getByText(/11 в версии .* 10 с координатами/),
  ).toBeVisible();
  expect(requests).toEqual([]);
  expect(failures).toEqual([]);
});

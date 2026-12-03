import { expect, test } from "@playwright/test";

test("keeps the document in view and the mobile menu keyboard-accessible", async ({
  page,
}) => {
  for (const width of [320, 390, 768, 1024, 1440, 1920]) {
    await page.setViewportSize({ width, height: 844 });
    await page.goto("/research/passports");
    const title = page.getByRole("heading", {
      name: "Аналитический паспорт недвижимости",
      exact: true,
    });
    await expect(title).toBeVisible();
    expect((await title.boundingBox())?.y).toBeLessThan(180);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth),
    ).toBe(width);
  }

  await page.setViewportSize({ width: 320, height: 844 });
  await page.reload();
  const menu = page.getByRole("button", { name: "Открыть навигацию" });
  await page.keyboard.press("Tab");
  await expect(
    page.getByRole("link", { name: "Перейти к содержимому" }),
  ).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();
  await menu.focus();
  await page.keyboard.press("Enter");
  const dialog = page.getByRole("dialog");
  await expect(
    dialog.getByRole("button", { name: "Закрыть навигацию" }),
  ).toBeFocused();
  await expect(
    dialog.getByRole("link", { name: "Аналитический паспорт недвижимости" }),
  ).toHaveAttribute("aria-current", "page");
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
  await expect(menu).toBeFocused();
});

test("preserves scoped links and desktop preferences", async ({ page }) => {
  const version = "c0b7b6cd-cf45-4d2d-b1c0-c2eead489417";
  await page.goto("/research/gis?version=" + version);
  const navigation = page.getByRole("navigation", {
    name: "Основная навигация",
  });
  await expect(
    navigation.getByRole("link", { name: "Реестр объявлений" }),
  ).toHaveAttribute("href", "/research/listings?version=" + version);
  await page.getByRole("button", { name: "Свернуть боковую панель" }).click();
  await expect(
    page.getByRole("button", { name: "Развернуть боковую панель" }),
  ).toHaveAttribute("aria-expanded", "false");
  await page.getByRole("button", { name: "Включить тёмную тему" }).click();
  await page.reload();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await expect(
    page.getByRole("button", { name: "Развернуть боковую панель" }),
  ).toBeVisible();
  expect(new URL(page.url()).searchParams.get("version")).toBe(version);
});

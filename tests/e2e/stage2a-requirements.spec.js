import { test, expect } from "@playwright/test";

test("dashboard lazy-loads only active locale and avoids duplicate initial dashboard fetch", async ({
  page,
}) => {
  const localeRequests = [];
  let dashboardRequests = 0;

  page.on("request", (req) => {
    const url = req.url();
    if (url.includes("/static/js/i18n/locales/")) {
      localeRequests.push(url.split("/").pop());
    }
    if (url.includes("/api/stats/dashboard")) {
      dashboardRequests += 1;
    }
  });

  await page.goto("/");
  await expect(page.locator(".dashboard-title")).toBeVisible();
  await page.waitForTimeout(250);

  // Should only load English by default (never all 8 locales on cold boot!)
  expect(localeRequests.length).toBeLessThanOrEqual(2);
  expect(localeRequests).not.toContain("ru.js");
  expect(localeRequests).not.toContain("de.js");
  expect(localeRequests).not.toContain("ja.js");
  expect(dashboardRequests).toBe(1);
});

test("API reference renders OpenAPI 3.1 nullable parameter types and groups supporter & ListenBrainz", async ({
  page,
}) => {
  await page.goto("/docs");
  await expect(page.locator(".api-group").first()).toBeVisible();

  const groupHeadings = await page.locator(".api-group h2").allTextContents();
  expect(groupHeadings).toContain("Supporter");
  expect(groupHeadings).toContain("ListenBrainz");

  // Expand /api/stats/dashboard and verify optional query params don't render broken 'value' type
  const dashEndpoint = page
    .locator(".api-endpoint")
    .filter({ hasText: "/api/stats/dashboard" })
    .first();
  await dashEndpoint.locator("summary").click();
  const detailText = await dashEndpoint.locator(".api-detail").textContent();
  expect(detailText).not.toContain("— value —");
  expect(detailText).toMatch(/string/);
});

test("de-slopped microcopy removes defensive browser banners, crypto/array jargon, and Chinese translationese", async ({
  page,
}) => {
  await page.goto("/settings#preferences");
  await expect(page.locator("#tab-preferences")).toBeVisible();

  const prefsTextEn = await page.locator("#tab-preferences").textContent();
  expect(prefsTextEn).not.toContain("IANA");
  // "Saved in this browser" should not be repeated under Theme mode and Palette
  expect(prefsTextEn).not.toContain("Saved in this browser");

  // Switch to Simplified Chinese dynamically and verify lazy locale loading + natural terminology
  await page.evaluate(() => {
    window.localStorage.setItem("navidrome-language", "zh-CN");
  });
  await page.reload();
  await expect(page.locator("#tab-preferences")).toBeVisible();
  const prefsTextZh = await page.locator("#tab-preferences").textContent();
  expect(prefsTextZh).toContain("合作艺人");
  expect(prefsTextZh).not.toContain("合作歌手");

  await page.goto("/");
  const bodyZh = await page.locator("body").textContent();
  expect(bodyZh).not.toContain("0=周一");
  expect(bodyZh).not.toContain("实时监听中");
});

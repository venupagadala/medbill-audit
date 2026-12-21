import { expect, test } from "@playwright/test";
import { WEB_URL, WEB_WITHOUT_API_URL } from "../playwright.config";

test("a visitor sees the sample bills", async ({ page }) => {
  await page.goto(WEB_URL);
  await expect(
    page.getByRole("heading", { name: "Emergency visit with chest image" }),
  ).toBeVisible();
});

test("a visitor is told what to do when the API is down", async ({ page }) => {
  await page.goto(WEB_WITHOUT_API_URL);
  await expect(page.getByText("The service may still be starting")).toBeVisible();
});

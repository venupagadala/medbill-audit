import { WEB_URL } from "../playwright.config";
import { expect, test } from "./support";

// The hosted API limits new sessions; a local one does not, so the answer is supplied here.
test("a visitor over the session limit is told so, not that the service is down", async ({ page }) => {
  await page.route("**/v1/sessions", (route) =>
    route.fulfill({
      status: 429,
      headers: { "Access-Control-Allow-Origin": WEB_URL },
      json: { code: "too_many_requests", message: "Too many new sessions. Please try again later." },
    }),
  );
  await page.goto(WEB_URL);
  await page.getByRole("button", { name: /^Check this bill/ }).click();
  await expect(page.getByRole("alert").filter({ hasText: "many bills" })).toBeVisible();
});

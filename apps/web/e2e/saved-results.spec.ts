import results from "../../../data/samples/er-001/results.json" with { type: "json" };
import { API_WITH_SAVED_RESULTS_URL, WEB_URL } from "../playwright.config";
import { countPossibleErrors } from "../src/lib/words";
import { documentPage, expect, expectAccessible, note, PHONE, test } from "./support";

test("a sample with saved results shows its findings at once", async ({ page, openCase, database }) => {
  // The page is the same. Only the API behind it differs.
  await page.route("**/v1/**", (route) => {
    const { pathname, search } = new URL(route.request().url());
    return route.continue({ url: `${API_WITH_SAVED_RESULTS_URL}${pathname}${search}` });
  });
  const statuses: string[] = [];
  page.on("response", async (response) => {
    if (/\/v1\/cases\/[0-9a-f-]+$/.test(response.url())) statuses.push((await response.json()).case.status);
  });
  const caseId = await openCase();

  const { findings } = results.audit;
  await expect(
    page.getByRole("heading", { name: `${countPossibleErrors(findings.length)} to ask about` }),
  ).toBeVisible();
  for (const { title } of findings) await expect(note(page, title)).toBeVisible();
  await expect(documentPage(page, "Hospital bill")).toBeVisible();
  await expect(documentPage(page, "Insurance statement")).toBeVisible();
  await expectAccessible(page);

  expect(new Set(statuses)).toEqual(new Set(["ready"]));
  const { rowCount } = await database.query("SELECT FROM app.jobs WHERE case_id = $1", [caseId]);
  expect(rowCount).toBe(0);
});

test("the sample opened from the phone's menu reaches its four findings", async ({ page, openCase }) => {
  void openCase; // deletes the case
  await page.route("**/v1/**", (route) => {
    const { pathname, search } = new URL(route.request().url());
    return route.continue({ url: `${API_WITH_SAVED_RESULTS_URL}${pathname}${search}` });
  });
  await page.setViewportSize(PHONE);
  await page.goto(WEB_URL);
  await page.getByRole("button", { name: "Menu" }).click();
  await page.getByRole("button", { name: /^Try the sample:/ }).click();
  await expect(page.getByRole("heading", { name: "4 possible errors to ask about" })).toBeVisible();
  for (const { title } of results.audit.findings) await expect(note(page, title)).toBeVisible();
});

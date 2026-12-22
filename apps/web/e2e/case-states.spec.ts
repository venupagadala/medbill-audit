import type { Page } from "@playwright/test";
import { WEB_URL } from "../playwright.config";
import { bill, eob } from "./sample-results";
import {
  documentPage,
  expect,
  expectAccessible,
  expectFocusOnContent,
  expectWakingNotice,
  PHONE,
  READY,
  test,
  sampleButton,
} from "./support";

const API_CASE = /\/v1\/cases\/[0-9a-f-]+(\/events.*)?$/;

/** Counts how often the page asks for the case itself. */
function countPolls(page: Page) {
  const polls = { count: 0 };
  page.on("request", (request) => {
    if (/\/v1\/cases\/[0-9a-f-]+$/.test(request.url()) && request.method() === "GET") polls.count++;
  });
  return polls;
}

/** Moves the page's clock until it asks again, and returns how long that took. */
async function timeToNextPoll(page: Page, polls: { count: number }) {
  const before = polls.count;
  for (let elapsed = 250; elapsed <= 40_000; elapsed += 250) {
    await page.clock.runFor(250);
    if (polls.count > before) return elapsed;
  }
  throw new Error("The page stopped asking");
}

function setHidden(page: Page, hidden: boolean) {
  return page.evaluate((value) => {
    Object.defineProperty(document, "hidden", { value, configurable: true });
    document.dispatchEvent(new Event("visibilitychange"));
  }, hidden);
}

test("progress shows the current step and what has happened", async ({ page, openCase, database }) => {
  await page.clock.install();
  const polls = countPolls(page);
  const positions: number[] = [];
  page.on("request", (request) => {
    const after = new URL(request.url()).searchParams.get("after");
    if (after) positions.push(Number(after));
  });
  const caseId = await openCase();
  const current = page.locator('[aria-current="step"]');
  await expect(current).toHaveText("NowWait for the reading service");
  await expect(page.getByText("may be waking up")).toBeHidden();
  await expectWakingNotice(page);

  await database.query("UPDATE app.cases SET status = 'extracting' WHERE id = $1", [caseId]);
  await database.query(
    "INSERT INTO app.case_events (case_id, type, message) VALUES ($1, 'step', 'Found 10 charges')",
    [caseId],
  );
  await page.clock.runFor(15_000);
  await expect(page.getByRole("heading", { name: "Reading your documents" })).toBeVisible();
  await expect(current).toHaveText("NowRead the documents");
  await expect(page.getByText("may be waking up")).toBeHidden();

  // Events already shown are kept, so they are never asked for again.
  await expect(page.getByText("Found 10 charges")).toBeVisible();
  for (let i = 0; i < 3; i++) await timeToNextPoll(page, polls);
  const firstAfter = positions.findIndex((position) => position > 0);
  expect(new Set(positions.slice(firstAfter)).size).toBe(1);
  await expect(page.getByText("Found 10 charges")).toHaveCount(1);
  await expectAccessible(page);
});

test("the page asks less and less often and stops when the case is finished", async ({
  page,
  openCase,
  saveResults,
}) => {
  await page.clock.install();
  const polls = countPolls(page);
  const caseId = await openCase();
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();

  const waits = [];
  for (let i = 0; i < 10; i++) waits.push(await timeToNextPoll(page, polls));
  expect(waits[5]).toBeGreaterThan(waits[0] * 2);
  expect(waits[9]).toBeGreaterThan(12_000);

  await saveResults(caseId, READY);
  await timeToNextPoll(page, polls);
  await expect(page.getByRole("heading", { name: "4 possible errors" })).toBeVisible();
  const finished = polls.count;
  await page.clock.runFor(120_000);
  expect(polls.count).toBe(finished);
});

test("the page does not ask while its tab is hidden", async ({ page, openCase }) => {
  await page.clock.install();
  const polls = countPolls(page);
  await openCase();
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
  await setHidden(page, true);
  await page.waitForLoadState("networkidle");
  const hidden = polls.count;
  await page.clock.runFor(120_000);
  expect(polls.count).toBe(hidden);
  await setHidden(page, false);
  await expect.poll(() => polls.count).toBe(hidden + 1);
});

test("requests never pile up behind a slow answer", async ({ page, openCase }) => {
  await page.clock.install();
  const polls = countPolls(page);
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  // A slow service cannot be produced locally, so real requests are held back.
  await page.route(API_CASE, async (route) => {
    await held;
    await route.continue();
  });
  await openCase();
  await expect(page.getByRole("heading", { name: "Opening your bill" })).toBeVisible();
  await expect.poll(() => polls.count).toBe(1);
  await page.clock.runFor(60_000);
  await expectWakingNotice(page);
  expect(polls.count).toBe(1);
  release();
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
});

test("when the API goes down the page keeps trying, then says so and can recover", async ({
  page,
  openCase,
}) => {
  await page.clock.install();
  const polls = countPolls(page);
  await openCase();
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();

  await page.route(API_CASE, (route) => route.abort());
  await timeToNextPoll(page, polls);
  await expect(page.getByText("The service did not answer. Trying again…")).toBeVisible();
  for (let i = 0; i < 5; i++) await timeToNextPoll(page, polls);
  await expect(page.getByRole("heading", { name: "The service is not answering" })).toBeVisible();
  await expect(page.getByText("Your bill is not lost.")).toBeVisible();
  const stopped = polls.count;
  await page.clock.runFor(120_000);
  expect(polls.count).toBe(stopped);
  await expectAccessible(page);

  await page.unroute(API_CASE);
  await page.getByRole("button", { name: "Try again" }).click();
  await expectFocusOnContent(page);
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
  await expectFocusOnContent(page);
});

test("a failed case gives the reason and a way on", async ({ page, openCase, saveResults }) => {
  // Results of an earlier attempt must not be marked as if they were current.
  await saveResults(await openCase(), {
    ...READY,
    status: "failed",
    failureReason: "Processing failed after several attempts.",
  });
  await expect(page.getByRole("heading", { name: "This bill could not be checked" })).toBeVisible();
  await expect(page.getByText("Processing failed after several attempts.")).toBeVisible();
  await expect(page.getByText("To have them checked, open the sample again.")).toBeVisible();
  await expect(documentPage(page, "Hospital bill")).toBeVisible();
  await expect(page.getByRole("button", { name: /^Note/ })).toHaveCount(0);
  await expectAccessible(page);
  await page.getByRole("link", { name: "See the sample bills" }).click();
  await expect(sampleButton(page)).toBeVisible();
});

test("a bill without line items explains how to ask for them", async ({ page, openCase, saveResults }) => {
  await saveResults(await openCase(), { status: "not_itemized", bill: { lines: [], totals: {} } });
  await expect(page.getByRole("heading", { name: "This bill does not list its charges" })).toBeVisible();
  await expect(page.getByText("does not mean the bill is right")).toBeVisible();
  await expect(page.getByText("Call or write to the hospital’s billing office")).toBeVisible();
  await expectAccessible(page);
});

test("a case that needs review shows which values are unclear and where", async ({
  page,
  openCase,
  saveResults,
}) => {
  await saveResults(await openCase(), {
    status: "needs_review",
    bill,
    eob,
    unclearFields: [
      {
        path: "/bill/lines/7/chargeCents",
        value: "$1,2?0.00",
        reason: "One digit is smudged.",
        evidence: bill.lines[7].evidence,
      },
      { path: "/eob/claimNumber", reason: "The number is cut off." },
    ],
  });
  await expect(page.getByRole("heading", { name: "could not be read clearly" })).toBeVisible();
  await expect(page.getByText("so the checks have not run yet")).toBeVisible();
  await expect(page.getByText("One digit is smudged.")).toBeVisible();
  await expect(page.getByText("$1,2?0.00")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Insurance statement: claim number" })).toBeVisible();

  await page.getByRole("button", { name: "Hospital bill, line 8: charge", exact: true }).click();
  await expect(
    documentPage(page, "Hospital bill").getByRole("button", { name: /^Note 1\. Unclear value/ }),
  ).toHaveAttribute("aria-current", "true");
  await expectAccessible(page);
  await page.setViewportSize(PHONE);
  await expectAccessible(page);
});

test("rows that were left out are named, and each can be chosen by itself", async ({
  page,
  openCase,
  saveResults,
}) => {
  await saveResults(await openCase(), {
    status: "needs_review",
    bill,
    eob,
    unclearFields: [
      { path: "/bill/lines/-", reason: "A row had no price.", evidence: bill.lines[1].evidence },
      { path: "/bill/lines/-", reason: "A row was cut off.", evidence: bill.lines[2].evidence },
      { path: "/eob/lines/-", reason: "A row was too faint." },
    ],
  });
  const onBill = page.getByRole("button", {
    name: "Hospital bill: some printed lines were left out",
    exact: true,
  });
  await expect(onBill).toHaveCount(2);
  await expect(
    page.getByRole("heading", { name: "Insurance statement: some printed lines were left out" }),
  ).toBeVisible();

  await onBill.nth(1).click();
  await expect(onBill.nth(1)).toHaveAttribute("aria-current", "true");
  await expect(onBill.nth(0)).not.toHaveAttribute("aria-current");
  const marks = documentPage(page, "Hospital bill").getByRole("button", { name: /^Note/ });
  await expect(marks.nth(1)).toHaveAttribute("aria-current", "true");
  await expect(marks.nth(0)).not.toHaveAttribute("aria-current");
});

test("an expired session says so and leads back to the samples", async ({ page, openCase, database }) => {
  const caseId = await openCase();
  await database.query(
    "UPDATE app.sessions SET expires_at = now() WHERE id = (SELECT session_id FROM app.cases WHERE id = $1)",
    [caseId],
  );
  await page.reload();
  await expect(page.getByRole("heading", { name: "Your private session has ended" })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("link", { name: "See the sample bills" }).click();
  await expect(sampleButton(page)).toBeVisible();
});

test("a case opened without its session is not shown", async ({ page, openCase }) => {
  await openCase();
  await page.evaluate(() => sessionStorage.clear());
  await page.reload();
  await expect(page.getByRole("heading", { name: "Your private session has ended" })).toBeVisible();
});

for (const address of ["00000000-0000-4000-8000-000000000000", "not-a-case"]) {
  test(`a case that does not exist is reported as unavailable: ${address}`, async ({ page, openCase }) => {
    await openCase();
    await page.goto(`${WEB_URL}/cases/${address}`);
    await expect(page.getByRole("heading", { name: "This bill is not available" })).toBeVisible();
  });
}

test.describe("when a page cannot be shown", () => {
  // The browser reports the error that the page explains to the visitor.
  test.use({ breaksPolicy: true });

  test("a page that cannot be shown says so, and can be tried again", async ({ page, openCase }) => {
    const caseId = await openCase();
    // An answer that is no case: the page cannot show it.
    await page.route(`**/v1/cases/${caseId}`, (route) =>
      route.fulfill({ headers: { "Access-Control-Allow-Origin": WEB_URL }, json: { documents: {} } }),
    );
    await page.reload();
    await expect(page.getByRole("heading", { name: "The service did not answer" })).toBeVisible();
    await expect(page).toHaveTitle("The service did not answer | medbill-audit");
    await expect(page.getByText("This is not medical or legal advice")).toBeVisible();
    await expectAccessible(page);

    await page.unroute(`**/v1/cases/${caseId}`);
    await page.getByRole("button", { name: "Try again" }).click();
    await expectFocusOnContent(page);
    await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
  });
});

test("an unknown address says so and leads back", async ({ page }) => {
  await page.goto(`${WEB_URL}/nothing-here`);
  await expect(page.getByRole("heading", { name: "There is no page" })).toBeVisible();
  await expect(page.getByText("This is not medical or legal advice")).toBeVisible();
  await page.getByRole("link", { name: "See the sample bills" }).click();
  await expect(sampleButton(page)).toBeVisible();
});

import { WEB_URL, WEB_WITH_WAKING_API_URL, WEB_WITHOUT_API_URL } from "../playwright.config";
import {
  expect,
  expectAccessible,
  expectFocusKept,
  expectFocusOnContent,
  expectWakingNotice,
  PHONE,
  test,
} from "./support";

const CASES = "**/v1/cases";

test("a visitor sees the sample bills and that they are fictional", async ({ page }) => {
  await page.goto(WEB_URL);
  await expect(
    page.getByRole("heading", { name: "Emergency visit with chest image" }),
  ).toBeVisible();
  await expect(page.getByText("are fictional. This is not medical or legal advice")).toBeVisible();
  await expectAccessible(page);
  await page.setViewportSize(PHONE);
  await expectAccessible(page);
});

test("the home page shows an example of a marked bill", async ({ page }) => {
  await page.goto(WEB_URL);
  const example = page.getByRole("figure");
  await expect(example.getByRole("table", { name: "Example lines from a fictional bill" })).toBeVisible();
  await expect(example.getByRole("row", { name: /^1 ?, marked: Chest image, two views/ })).toHaveCount(2);
  await expect(example).toContainText("Possible duplicate charge.");
});

test("a first visitor learns why the samples take long", async ({ page }) => {
  await page.goto(WEB_WITH_WAKING_API_URL, { waitUntil: "commit" });
  await expect(page.getByText("Loading sample bills…")).toBeVisible();
  await expect(page.getByText("may be waking up")).toBeHidden();
  await expectWakingNotice(page);
  await expect(page.getByRole("heading", { name: "Second sample" })).toBeVisible({ timeout: 15_000 });
});

test("only one sample can be opened at a time", async ({ page }) => {
  const sessions: string[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/v1/sessions")) sessions.push(request.method());
  });
  await page.goto(WEB_WITH_WAKING_API_URL, { waitUntil: "commit" });
  const second = page.getByRole("button", { name: /^Check this bill.*Second sample/ });
  await expect(second).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: /^Check this bill.*First sample/ }).click();
  await expect(page.getByRole("button", { name: /^Opening the bill.*First sample/ })).toBeVisible();
  await expect(second).toBeDisabled();
  await second.click({ force: true });
  await expect(page.getByRole("button", { name: /^Opening the bill/ })).toHaveCount(1);
  expect(sessions).toEqual(["POST"]);
});

test("a visitor is told what to do when the API is down", async ({ page }) => {
  await page.goto(WEB_WITHOUT_API_URL);
  await expect(page.getByText("The service may still be starting")).toBeVisible();
  // Every state of the page has a title, also while it is trying again.
  await page.evaluate(() => {
    const titles = new Set<string>();
    new MutationObserver(() => titles.add(document.title)).observe(document.documentElement, {
      childList: true,
      subtree: true,
      characterData: true,
    });
    Object.assign(window, { titles });
  });
  const answer = page.waitForResponse((response) => response.url().startsWith(WEB_WITHOUT_API_URL));
  await page.getByRole("button", { name: "Try again" }).click();
  await expectFocusOnContent(page);
  await (await answer).finished();
  await expect(page).toHaveTitle("The service did not answer | medbill-audit");
  await expect(page.getByText("The service may still be starting")).toBeVisible();
  const titles = await page.evaluate(() => [...(window as unknown as { titles: Set<string> }).titles]);
  expect(titles).not.toContain("");
  await expect(page.getByText("This is not medical or legal advice")).toBeVisible();
  await expectAccessible(page);
});

test("an unknown address says so and leads back", async ({ page }) => {
  await page.goto(`${WEB_URL}/nothing-here`);
  await expect(page.getByRole("heading", { name: "There is no page" })).toBeVisible();
  await expect(page.getByText("This is not medical or legal advice")).toBeVisible();
  await page.getByRole("link", { name: "See the sample bills" }).click();
  await expect(page.getByRole("heading", { name: "Is your hospital bill right?" })).toBeVisible();
});

test("opening a sample explains a long wait and ignores a second click", async ({ page, openCase }) => {
  let requests = 0;
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  // A sleeping service cannot be produced locally, so the real request is held back.
  await page.route(CASES, async (route) => {
    requests++;
    await held;
    await route.continue();
  });
  const opened = openCase();

  await expect(page.getByRole("button", { name: /^Opening the bill/ })).toBeVisible();
  await page.getByRole("button", { name: /^Opening the bill/ }).click({ force: true });
  await expect(page.getByText("may be waking up")).toBeHidden();
  await expectWakingNotice(page);

  release();
  await opened;
  expect(requests).toBe(1);
});

test("a sample that cannot be opened can be tried again", async ({ page, openCase }) => {
  await page.route(CASES, (route) => route.abort());
  await page.goto(WEB_URL);
  await page.getByRole("button", { name: /^Check this bill/ }).click();
  await expect(page.getByText("the service did not answer")).toBeVisible();
  await expectAccessible(page);

  await page.unroute(CASES);
  await openCase();
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
});

test("a visitor who reached the case limit can start a new session", async ({
  page,
  openCase,
  database,
}) => {
  const first = await openCase();
  await database.query(
    `INSERT INTO app.cases (session_id, title)
      SELECT session_id, title FROM app.cases, generate_series(1, 19) WHERE id = $1`,
    [first],
  );
  await page.goto(WEB_URL);
  await page.getByRole("button", { name: /^Check this bill/ }).click();
  await expect(page.getByText("as many bills as one private session allows")).toBeVisible();
  await page.route(CASES, async (route) => {
    await expectFocusKept(page);
    await route.continue();
  });
  await page.getByRole("button", { name: "Start a new session" }).click();
  await page.waitForURL((url) => url.pathname.startsWith("/cases/") && !url.pathname.endsWith(first));
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
});

test("an expired session is replaced when a sample is opened", async ({ page, openCase, database }) => {
  const first = await openCase();
  await database.query(
    "UPDATE app.sessions SET expires_at = now() WHERE id = (SELECT session_id FROM app.cases WHERE id = $1)",
    [first],
  );
  expect(await openCase()).not.toBe(first);
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
});

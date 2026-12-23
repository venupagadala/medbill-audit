// Loading and opening the sample from the home page, in every state.
import type { Locator, Page, Route } from "@playwright/test";
import { SAMPLE_AREA_ID } from "../src/lib/focus";
import { WEB_URL } from "../playwright.config";
import { answer, CASES_URL, DESKTOP, HEADLINE, lines, openButtons, SAMPLE, SAMPLES_URL, SESSIONS_URL } from "./home-page";
import { expect, expectAccessible, PHONE, sampleButton, test } from "./support";

const CORS = { "Access-Control-Allow-Origin": WEB_URL };
const NOT_LOADED = "The sample bill could not be loaded because the service did not answer.";
const NOT_OPENED = "The bill could not be opened because the service did not answer.";
const OFFLINE = "You seem to be offline. Connect to the internet, then try again.";
const TOO_MANY = "You have opened many bills today. Please come back tomorrow.";
const VISITS_LIMITED =
  "The bill could not be opened because the app is limiting new visits for now. Please try again later.";
const CASE_LIMIT = "as many bills as one private session allows";
const WAKING = "may be waking up. That takes about a minute.";

const PLACES = ["sample", "header", "end"] as const;
type Place = (typeof PLACES)[number];

const area = (page: Page) => page.locator(`#${SAMPLE_AREA_ID}`);
const tryAgain = (page: Page) => page.getByRole("button", { name: "Try again" });
const alert = (page: Page, text: string) => page.getByRole("alert").filter({ hasText: text });
const headerButton = (page: Page) =>
  // Behind the closed menu of a phone, it is hidden.
  page.getByRole("banner").getByRole("button", { name: /^(Try the sample|Opening the bill…)/, includeHidden: true });

const button = (page: Page, place: Place) =>
  ({
    sample: area(page).getByRole("button").first(),
    header: headerButton(page),
    end: page.locator("#sample-end").getByRole("button").first(),
  })[place];

/** Presses the button of one place, first opening the phone's menu when it is in there. */
async function press(page: Page, place: Place) {
  const menu = page.getByRole("button", { name: "Menu" });
  if (place === "header" && (await menu.isVisible())) await menu.click();
  await button(page, place).click();
}

/** Holds every request to an address until the returned function is called. */
async function hold(page: Page, url: string) {
  let release = () => {};
  const held = new Promise<void>((resolve) => (release = resolve));
  let count = 0;
  await page.route(url, async (route: Route) => {
    count++;
    await held;
    await route.continue();
  });
  return { release, count: () => count };
}

const billTop = (page: Page) =>
  page.locator(".bill-sheet").evaluate((bill) => bill.getBoundingClientRect().top + scrollY);

for (const fontSize of [16, 32]) {
  test(`the bill stays put from loading to ready at every width with ${fontSize} px text`, async ({ page }) => {
    const browser = await page.context().newCDPSession(page);
    await browser.send("Page.enable");
    await browser.send("Page.setFontSizes", { fontSizes: { standard: fontSize } });
    for (const width of [320, 390, 640, 768, 864, 1024, 1440, 1920]) {
      await page.clock.install();
      const samples = await hold(page, SAMPLES_URL);
      await page.setViewportSize({ width, height: 844 });
      await page.goto(WEB_URL);
      await expect(area(page).getByText("Loading the sample bill…")).toBeVisible();
      await page.evaluate(() => document.fonts.ready.then(() => {}));
      const before = await billTop(page);
      await page.clock.fastForward(5_000);
      await expect(area(page).getByText(WAKING)).toBeVisible();
      expect(await billTop(page), `waking at ${width}`).toBe(before);
      samples.release();
      await expect(sampleButton(page)).toBeVisible();
      expect(await billTop(page), `ready at ${width}`).toBe(before);
      await page.unroute(SAMPLES_URL);
    }
  });
}

for (const size of [PHONE, DESKTOP]) {
  test(`the sample can be opened from the first screen at ${size.width} px`, async ({ page, openCase }) => {
    await page.setViewportSize(size);
    await page.goto(WEB_URL);
    await expect(page).toHaveTitle("medbill-audit: see what to question on a hospital bill");
    await expect(sampleButton(page)).toHaveAccessibleName(`Check the sample bill: ${SAMPLE}`);
    for (const part of [
      page.getByRole("heading", { level: 1, name: HEADLINE }),
      page.getByText("medbill-audit looks for possible errors"),
      sampleButton(page),
    ]) {
      await expect(part).toBeInViewport({ ratio: 1 });
    }
    await openCase();
    await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
  });

  test(`nothing moves as the sample loads, wakes and arrives at ${size.width} px`, async ({ page }) => {
    await page.clock.install();
    const samples = await hold(page, SAMPLES_URL);
    await page.setViewportSize(size);
    await page.goto(WEB_URL);
    await expect(area(page).getByText("Loading the sample bill…")).toBeVisible();
    const before = await billTop(page);
    await page.clock.fastForward(5_000);
    await expect(area(page).getByRole("status").getByText(WAKING)).toBeVisible();
    expect(await billTop(page)).toBe(before);
    samples.release();
    await expect(sampleButton(page)).toBeVisible();
    expect(await billTop(page)).toBe(before);
  });

  for (const place of PLACES) {
    test(`opening from the ${place} button shows its news in view at ${size.width} px`, async ({
      page,
      openCase,
    }) => {
      void openCase; // deletes the case
      await page.clock.install();
      await page.setViewportSize(size);
      await page.goto(WEB_URL);
      await expect(sampleButton(page)).toBeVisible();
      const top = await billTop(page);

      await page.route(CASES_URL, (route) => route.abort());
      await press(page, place);
      const message = alert(page, NOT_OPENED);
      await expect(message).toBeInViewport({ ratio: 1 });
      await expect(page.getByRole("alert").filter({ hasText: /./ })).toHaveCount(1);
      await expect(button(page, place)).toHaveAttribute("aria-disabled", "false");
      expect(await billTop(page)).toBe(top);

      await page.unroute(CASES_URL);
      const cases = await hold(page, CASES_URL);
      await button(page, place).click();
      await expect(message).toHaveCount(0);
      await expect(openButtons(page).filter({ hasText: "Opening the bill…" })).not.toHaveCount(0);
      await expect(button(page, place)).toBeFocused();
      await expect(page.getByText(WAKING).filter({ visible: true })).toHaveCount(0);
      expect(await billTop(page)).toBe(top);

      await page.clock.fastForward(5_000);
      await expect(page.getByRole("status").getByText(WAKING).filter({ visible: true })).toBeInViewport({
        ratio: 1,
      });
      expect(await billTop(page)).toBe(top);

      // A second press on any of the three buttons opens nothing.
      for (const other of PLACES) {
        await expect(button(page, other)).toHaveText("Opening the bill…");
        await expect(button(page, other)).toHaveAttribute("aria-disabled", "true");
        await button(page, other).dispatchEvent("click");
      }
      expect(cases.count()).toBe(1);
      cases.release();
      await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
      expect(cases.count()).toBe(1);
    });
  }
}

for (const place of PLACES) {
  test(`a press at the bottom of a short window brings the ${place} button's message into view`, async ({ page }) => {
    await page.route(CASES_URL, (route) => route.abort());
    await page.setViewportSize({ width: PHONE.width, height: place === "header" ? 400 : 500 });
    await page.goto(WEB_URL);
    await expect(sampleButton(page)).toBeVisible();
    if (place === "header") await page.getByRole("button", { name: "Menu" }).click();
    else await button(page, place).evaluate((element) => element.scrollIntoView({ block: "end" }));
    await button(page, place).click();
    await expect(alert(page, NOT_OPENED)).toBeInViewport({ ratio: 1 });
  });
}

test("a list that arrives after 60 seconds can still be opened", async ({ page }) => {
  await page.clock.install();
  const samples = await hold(page, SAMPLES_URL);
  await page.goto(WEB_URL);
  await expect(area(page).getByText("Loading the sample bill…")).toBeVisible();
  await page.clock.fastForward(60_000);
  await expect(area(page).getByText("Loading the sample bill…")).toBeVisible();
  samples.release();
  await expect(sampleButton(page)).toBeVisible();
});

test("a service that never answers is given up after 90 seconds, and can be tried again", async ({ page }) => {
  await page.clock.install();
  await page.route(SAMPLES_URL, () => {});
  await page.goto(WEB_URL);
  await expect(area(page).getByText("Loading the sample bill…")).toBeVisible();
  await page.clock.fastForward(89_000);
  await expect(tryAgain(page)).toHaveCount(0);
  await page.clock.fastForward(1_000);
  await expect(alert(page, NOT_LOADED)).toBeVisible();
  await expect(tryAgain(page)).toBeVisible();
  // The rest of the page still works.
  await page.getByRole("button", { name: "Show all four" }).click();
  await expect(page.getByText("4 of 4 found")).toBeVisible();

  await page.unroute(SAMPLES_URL);
  await tryAgain(page).click();
  await expect(area(page)).toBeFocused();
  await expect(sampleButton(page)).toBeVisible();
});

test("a list that cannot be loaded is explained, and every button leads to it", async ({ page }) => {
  const answers = [
    (route: Route) => route.abort(),
    (route: Route) => route.fulfill({ status: 500, headers: CORS }),
    (route: Route) => route.fulfill({ headers: CORS, json: { samples: {} } }),
  ];
  let requests = 0;
  await page.route(SAMPLES_URL, (route) => answers[Math.min(requests++, answers.length - 1)](route));
  const logged: string[] = [];
  page.on("console", (message) => logged.push(message.text()));
  await page.setViewportSize(PHONE);
  await page.goto(WEB_URL);
  for (const attempt of [1, 2, 3]) {
    await expect.poll(() => requests).toBe(attempt);
    await expect(alert(page, NOT_LOADED)).toBeVisible();
    if (attempt < 3) await tryAgain(page).click();
  }
  await expectAccessible(page);
  for (const reason of ["TypeError", "status 500", "status 200"]) {
    expect(logged).toContain(`The sample list could not be loaded: ${reason}`);
  }

  for (const place of ["header", "end"] as const) {
    await page.locator("#sample-end").scrollIntoViewIfNeeded();
    await press(page, place);
    await expect(area(page)).toBeFocused();
    await expect(tryAgain(page)).toBeInViewport({ ratio: 1 });
    await expect(page.getByRole("button", { name: "Menu" })).toHaveAttribute("aria-expanded", "false");
  }
  await page.keyboard.press("Tab");
  await expect(tryAgain(page)).toBeFocused();
  await page.unroute(SAMPLES_URL);
  await page.keyboard.press("Enter");
  await expect(sampleButton(page)).toBeVisible();
});

test("trying again while offline stays on the home page", async ({ page, context }) => {
  await page.route(SAMPLES_URL, (route) => route.abort());
  await page.goto(WEB_URL);
  await expect(alert(page, NOT_LOADED)).toBeVisible();
  await page.unroute(SAMPLES_URL);
  await context.setOffline(true);
  let requests = 0;
  page.on("request", (request) => {
    if (request.url() === SAMPLES_URL) requests++;
  });
  for (const attempt of [1, 2]) {
    await tryAgain(page).click();
    await expect.poll(() => requests).toBe(attempt);
    await expect(alert(page, OFFLINE)).toBeVisible();
    await expect(page.getByRole("heading", { level: 1, name: HEADLINE })).toBeVisible();
    expect(page.url()).toBe(`${WEB_URL}/`);
  }
  await context.setOffline(false);
  await tryAgain(page).click();
  await expect(sampleButton(page)).toBeVisible();
});

test("opening while offline says so", async ({ page, context }) => {
  await page.goto(WEB_URL);
  await expect(sampleButton(page)).toBeVisible();
  await context.setOffline(true);
  await sampleButton(page).click();
  await expect(alert(page, OFFLINE)).toBeVisible();
  await expect(sampleButton(page)).toHaveAttribute("aria-disabled", "false");
});

for (const size of [PHONE, DESKTOP]) {
  for (const place of PLACES) {
    test(`a visitor who opened too many bills is told at the ${place} button at ${size.width} px`, async ({
      page,
    }) => {
      // The daily limit is high, so its answer is put in the API's place.
      await page.route(CASES_URL, (route) =>
        route.fulfill({ status: 429, headers: CORS, json: { code: "too_many_requests", message: "Too many." } }),
      );
      await page.setViewportSize(size);
      await page.goto(WEB_URL);
      await expect(sampleButton(page)).toBeVisible();
      await press(page, place);
      await expect(alert(page, TOO_MANY)).toBeInViewport({ ratio: 1 });
      await expect(button(page, place)).toHaveAttribute("aria-disabled", "false");
      await expectAccessible(page);
      // Only the header's message covers part of the page, so only it can be closed.
      const close = page.getByRole("button", { name: "Close" });
      await expect(close).toHaveCount(place === "header" ? 1 : 0);
      if (place === "header") {
        await close.click();
        await expect(alert(page, TOO_MANY)).toHaveCount(0);
        await expect(button(page, place)).toBeFocused();
      }
    });
  }
}

/** Refuses new sessions, as the hosted API does at a limit, until the returned function is called. */
async function limitVisits(page: Page) {
  let isLimited = true;
  await page.route(SESSIONS_URL, (route) =>
    isLimited
      ? route.fulfill({ status: 429, headers: CORS, json: { code: "too_many_requests", message: "Too many." } })
      : route.continue(),
  );
  return () => {
    isLimited = false;
  };
}

for (const size of [PHONE, DESKTOP]) {
  for (const place of PLACES) {
    test(`a refused new visit is explained at the ${place} button at ${size.width} px`, async ({ page, openCase }) => {
      void openCase; // deletes the case
      const accept = await limitVisits(page);
      await page.setViewportSize(size);
      await page.goto(WEB_URL);
      await expect(sampleButton(page)).toBeVisible();
      const top = await billTop(page);
      await press(page, place);
      const message = page.getByRole("alert").filter({ hasText: "limiting new visits" });
      await expect(message).toHaveText(VISITS_LIMITED);
      await expect(message).toBeInViewport({ ratio: 1 });
      await expect(page.locator("[role=alert], [role=status]").filter({ hasText: /waking up|many bills/ })).toHaveCount(0);
      expect(await billTop(page)).toBe(top);
      await expect(button(page, place)).toHaveAttribute("aria-disabled", "false");
      await expect(page.getByRole("button", { name: "Close" })).toHaveCount(place === "header" ? 1 : 0);
      await expectAccessible(page);

      accept();
      await button(page, place).click();
      await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
    });
  }
}

test("a new session that is refused at the case limit is explained", async ({ page }) => {
  await page.route(CASES_URL, (route) =>
    route.fulfill({ status: 409, headers: CORS, json: { code: "case_limit_reached", message: "Too many." } }),
  );
  await page.goto(WEB_URL);
  await sampleButton(page).click();
  await expect(alert(page, CASE_LIMIT)).toBeVisible();
  await limitVisits(page);
  const startNew = page.getByRole("button", { name: "Start a new session" });
  await startNew.click();
  await expect(alert(page, VISITS_LIMITED)).toBeVisible();
  await expect(alert(page, CASE_LIMIT)).toHaveCount(0);
  await expect(startNew).toHaveCount(0);
  await expect(sampleButton(page)).toBeFocused();
});

test("a visitor who reached the case limit can start a new session at each button", async ({
  page,
  openCase,
  database,
}) => {
  let last = await openCase();
  // Where the bill is below the button, the longest message must not push it.
  await page.setViewportSize(PHONE);
  for (const place of PLACES) {
    await database.query(
      `INSERT INTO app.cases (session_id, title)
        SELECT session_id, title FROM app.cases, generate_series(1, 19) WHERE id = $1`,
      [last],
    );
    await page.goto(WEB_URL);
    await expect(sampleButton(page)).toBeVisible();
    const top = await billTop(page);
    await press(page, place);
    await expect(alert(page, CASE_LIMIT)).toBeInViewport({ ratio: 1 });
    expect(await billTop(page)).toBe(top);
    await expectAccessible(page);
    const cases = await hold(page, CASES_URL);
    await page.getByRole("button", { name: "Start a new session" }).click();
    await expect(button(page, place)).toBeFocused();
    cases.release();
    await page.waitForURL((url) => url.pathname.startsWith("/cases/") && !url.pathname.endsWith(last));
    await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
    last = page.url().split("/cases/")[1];
    await page.unroute(CASES_URL);
  }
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

test("Back returns to the home page after a section link was used", async ({ page, openCase }) => {
  void openCase; // deletes the case
  await page.goto(WEB_URL);
  await expect(sampleButton(page)).toBeVisible();
  await page.getByRole("banner").getByRole("link", { name: "Privacy" }).click();
  await press(page, "header");
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1, name: HEADLINE })).toBeVisible();
  await expect(sampleButton(page)).toBeVisible();
});

const CLOSINGS: [string, (page: Page) => Promise<void>][] = [
  ["the Menu button", (page) => page.getByRole("button", { name: "Menu" }).click()],
  ["Escape", (page) => page.keyboard.press("Escape")],
  [
    "a section link",
    async (page) => {
      await page.getByRole("banner").getByRole("link", { name: "Privacy" }).click();
      // The router scrolls once more as it writes the address.
      await expect(page).toHaveURL(`${WEB_URL}/#privacy`);
    },
  ],
];

/** What must not change when a message arrives: the place on the page, the bill and the focus. */
const stillness = (page: Page) =>
  page.evaluate(() => ({
    scroll: scrollY,
    bill: document.querySelector(".bill-sheet")!.getBoundingClientRect().top + scrollY,
    focus: document.activeElement!.outerHTML.slice(0, 120),
  }));

for (const [name, closeMenu] of CLOSINGS) {
  for (const news of ["failure", "waking notice"] as const) {
    test(`the header's ${news} is shown after ${name} closed the phone's menu`, async ({ page }) => {
      let fail = () => {};
      const held = new Promise<void>((resolve) => (fail = resolve));
      await page.route(CASES_URL, async (route) => {
        await held;
        await route.abort();
      });
      await page.clock.install();
      await page.emulateMedia({ reducedMotion: "reduce" });
      await page.setViewportSize(PHONE);
      await page.goto(WEB_URL);
      await expect(sampleButton(page)).toBeVisible();
      await press(page, "header");
      await closeMenu(page);
      const menu = page.getByRole("button", { name: "Menu" });
      await expect(menu).toHaveAttribute("aria-expanded", "false");
      // The busy button stays in view until the news comes.
      await expect(headerButton(page)).toBeInViewport({ ratio: 1 });
      const before = await stillness(page);

      if (news === "failure") fail();
      else await page.clock.fastForward(5_000);
      const message =
        news === "failure" ? alert(page, NOT_OPENED) : page.getByRole("banner").getByText(WAKING);
      await expect(message).toBeInViewport({ ratio: 1 });
      await expect(headerButton(page)).toBeInViewport({ ratio: 1 });
      expect(await stillness(page)).toEqual(before);
      await expectAccessible(page);

      if (news === "failure") {
        await page.getByRole("button", { name: "Close" }).focus();
        await page.keyboard.press("Enter");
        await expect(message).toHaveCount(0);
        await expect(headerButton(page)).toBeHidden();
        // After a section link, the focus goes back to the section.
        await expect(name === "a section link" ? page.locator("#privacy") : menu).toBeFocused();
        expect(await page.evaluate(() => scrollY)).toBe(before.scroll);
      }
    });
  }
}

test("Close gives the focus back to Menu, not to a section from an earlier try", async ({ page }) => {
  await page.route(CASES_URL, (route) => route.abort());
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize(PHONE);
  await page.goto(WEB_URL);
  await expect(sampleButton(page)).toBeVisible();
  const menu = page.getByRole("button", { name: "Menu" });
  const close = page.getByRole("button", { name: "Close" });

  await press(page, "header");
  await expect(alert(page, NOT_OPENED)).toBeVisible();
  await page.getByRole("banner").getByRole("link", { name: "Privacy" }).click();
  await expect(page).toHaveURL(`${WEB_URL}/#privacy`);
  await close.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#privacy")).toBeFocused();

  await press(page, "header");
  await expect(alert(page, NOT_OPENED)).toBeVisible();
  await menu.click();
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await expect(close).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(menu).toBeFocused();
});

test("a bill that opens after the visitor went Back does not take them to it", async ({ page, openCase }) => {
  const first = await openCase();
  await page.getByRole("banner").getByRole("link", { name: "medbill-audit" }).click();
  await expect(sampleButton(page)).toBeVisible();
  const cases = await hold(page, CASES_URL);
  await sampleButton(page).click();
  await expect.poll(cases.count).toBe(1);
  await page.goBack();
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
  const created = page.waitForResponse((response) => response.url() === CASES_URL);
  cases.release();
  await (await created).finished();
  await page.waitForLoadState("networkidle");
  await expect(page).toHaveURL(`${WEB_URL}/cases/${first}`);
});

/** A phone whose header button was pressed and whose menu was closed again, before there is any news. */
async function closeMenuBeforeTheNews(page: Page, size: { width: number; height: number }) {
  let fail = () => {};
  const held = new Promise<void>((resolve) => (fail = resolve));
  await page.route(CASES_URL, async (route) => {
    await held;
    await route.abort();
  });
  await page.clock.install();
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize(size);
  await page.goto(WEB_URL);
  await expect(sampleButton(page)).toBeVisible();
  await press(page, "header");
  await page.getByRole("button", { name: "Menu" }).click();
  return {
    failure: async () => {
      fail();
      await expect(alert(page, NOT_OPENED)).toBeVisible();
    },
    "waking notice": async () => {
      await page.clock.fastForward(5_000);
      await expect(page.getByRole("banner").getByText(WAKING)).toBeVisible();
    },
  };
}

const headerMessage = (page: Page) => page.getByRole("banner").locator(".pop p").filter({ hasText: /./ });

/** Whether a visitor can see the middle of an element: it is in the window with nothing over it. */
const isUncovered = (element: Locator) =>
  element.evaluate((target) => {
    const box = target.getBoundingClientRect();
    return target.contains(document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2));
  });

for (const news of ["failure", "waking notice"] as const) {
  for (const width of [375, PHONE.width]) {
  test(`the header's ${news} never covers the answer to a pressed line at ${width} px`, async ({ page }) => {
    const arrive = await closeMenuBeforeTheNews(page, { width, height: 844 });
    await arrive[news]();
    const pressed = new Set<number>();
    for (const [index, line] of (await lines(page).all()).entries()) {
      for (const height of [20, 150, 300, 420, 540, 660, 780, 830]) {
        await line.evaluate((element, to) => {
          const box = element.getBoundingClientRect();
          scrollTo({ top: scrollY + box.top + box.height / 2 - to, behavior: "instant" });
        }, height);
        // What lies under the message or the answer cannot be pressed.
        if (!(await isUncovered(line))) continue;
        await line.click();
        pressed.add(index);
        expect(await isUncovered(answer(page).getByRole("heading")), `line ${index} at ${height}`).toBe(true);
        await expect(headerMessage(page)).toBeInViewport({ ratio: 1 });
      }
    }
    expect(pressed.size).toBe(await lines(page).count());

    // The menu and the sections stay within reach.
    await page.getByRole("button", { name: "Menu" }).click();
    await page.getByRole("banner").getByRole("link", { name: "Privacy" }).click();
    await expect.poll(() => isUncovered(page.locator("#privacy h2").first())).toBe(true);
    await expect(headerMessage(page)).toBeInViewport({ ratio: 1 });
  });
  }

  test(`the header's ${news} never hides the control that Tab moves to`, async ({ page }) => {
    const arrive = await closeMenuBeforeTheNews(page, PHONE);
    await arrive[news]();
    const hidden: string[] = [];
    for (const key of ["Tab", "Shift+Tab"]) {
      // From one end of the page to the other.
      await page.getByRole(key === "Tab" ? "link" : "button", key === "Tab" ? { name: "Skip to the content" } : { name: "Menu" }).focus();
      if (key === "Shift+Tab") await page.locator("footer a").last().focus();
      for (let step = 0; step < 60; step++) {
        await page.keyboard.press(key);
        const control = page.locator(":focus");
        if ((await control.count()) === 0) break;
        const name = await control.evaluate((element) => {
          const box = element.getBoundingClientRect();
          // A line of the bill is pressed by its whole row, and a choice by its whole label.
          const area = element.closest("tr, label") ?? element;
          const top = document.elementFromPoint(box.x + Math.min(box.width / 2, 20), box.y + box.height / 2);
          return area.contains(top) ? "" : element.outerHTML.slice(0, 80);
        });
        if (name) hidden.push(`${key}: ${name}`);
      }
    }
    expect(hidden).toEqual([]);
  });

  test(`the header's ${news} leaves room on a small window with doubled text`, async ({ page }) => {
    const browser = await page.context().newCDPSession(page);
    await browser.send("Page.enable");
    await browser.send("Page.setFontSizes", { fontSizes: { standard: 32 } });
    const size = { width: 320, height: 568 };
    const arrive = await closeMenuBeforeTheNews(page, size);
    await lines(page).last().evaluate((line) => line.scrollIntoView({ block: "end", behavior: "instant" }));
    const before = await stillness(page);
    await arrive[news]();
    expect(await stillness(page)).toEqual(before);

    const panel = (await page.getByRole("navigation", { name: "Main" }).boundingBox())!;
    expect(size.height - (panel.y + panel.height)).toBeGreaterThanOrEqual(size.height / 5);
    await expect(headerMessage(page)).toBeInViewport();
    // Reaching the panel's controls scrolls the panel, never the page.
    const controls = [headerButton(page)];
    if (news === "failure") controls.push(page.getByRole("button", { name: "Close" }));
    for (const control of [...controls, ...controls.slice(0, 1)]) {
      await control.focus();
      await expect(control).toBeInViewport();
    }
    expect(await page.evaluate(() => scrollY)).toBe(before.scroll);

    await page.getByRole("button", { name: "Menu" }).click();
    const last = page.getByRole("banner").getByRole("link", { name: "Questions" });
    await last.evaluate((element) => element.scrollIntoView({ block: "nearest", behavior: "instant" }));
    await expect(last).toBeInViewport({ ratio: 1 });
  });
}

test("Close gives the focus back to the section that a link led to", async ({ page }) => {
  const arrive = await closeMenuBeforeTheNews(page, PHONE);
  await page.getByRole("button", { name: "Menu" }).click();
  await page.getByRole("banner").getByRole("link", { name: "What we check" }).click();
  await arrive.failure();
  const section = page.locator("#checks");
  await expect(section).toBeFocused();
  const scroll = await page.evaluate(() => scrollY);
  await page.getByRole("button", { name: "Close" }).focus();
  await page.keyboard.press("Enter");
  await expect(section).toBeFocused();
  expect(await page.evaluate(() => scrollY)).toBe(scroll);
});

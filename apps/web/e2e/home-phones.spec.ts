// The home page on narrow phones, with large text and with the keyboard.
import type { Locator, Page } from "@playwright/test";
import { WEB_URL } from "../playwright.config";
import { answer, CASES_URL, DESKTOP, lines } from "./home-page";
import { expect, expectAccessible, PHONE, sampleButton, test } from "./support";

const NOT_OPENED = "The bill could not be opened because the service did not answer.";
const WAKING = "may be waking up. That takes about a minute.";
const SECTIONS = [
  ["How it works", "How it works: follow one line"],
  ["What we check", "What we check"],
  ["Privacy", "What happens with your data"],
  ["Questions", "Questions"],
];

const menuButton = (page: Page) => page.getByRole("button", { name: "Menu" });
const headerButton = (page: Page) =>
  page.getByRole("banner").getByRole("button", { name: /^(Try the sample|Opening the bill…)/, includeHidden: true });
const closeButton = (page: Page) => page.getByRole("button", { name: "Close" });
const link = (page: Page, name: string) => page.getByRole("banner").getByRole("link", { name });
/** What holds the phone's menu and the header's message. */
const box = (page: Page) => page.getByRole("navigation", { name: "Main" });
const strip = (page: Page) => page.locator(".more");
const scroll = (page: Page) => page.evaluate(() => scrollY);
const billTop = (page: Page) =>
  page.locator(".bill-sheet").evaluate((bill) => bill.getBoundingClientRect().top + scrollY);

/** Whether part of an element is in the window with nothing over it. */
const isInSight = (element: Locator) =>
  element.evaluate((target) => {
    const { top, bottom, left, right } = target.getBoundingClientRect();
    const x = (Math.max(left, 0) + Math.min(right, innerWidth)) / 2;
    const y = (Math.max(top, 0) + Math.min(bottom, innerHeight)) / 2;
    return target.contains(document.elementFromPoint(x, y));
  });

async function open(page: Page, size: { width: number; height: number }, fontSize = 16) {
  const browser = await page.context().newCDPSession(page);
  await browser.send("Page.enable");
  await browser.send("Page.setFontSizes", { fontSizes: { standard: fontSize } });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.setViewportSize(size);
  await page.goto(WEB_URL);
  await expect(sampleButton(page)).toBeVisible();
}

/** Every bill that is opened from now on waits, and fails when the returned function is called. */
async function failingCases(page: Page) {
  let fail = () => {};
  await page.route(CASES_URL, async (route) => {
    await new Promise<void>((resolve) => (fail = resolve));
    await route.abort();
  });
  return async () => {
    const message = page.getByRole("alert").filter({ hasText: NOT_OPENED });
    await expect
      .poll(async () => {
        fail();
        return message.count();
      })
      .toBe(1);
  };
}

async function pressHeader(page: Page) {
  if (!(await headerButton(page).isVisible())) await menuButton(page).click();
  await headerButton(page).click();
}

for (const [width, height] of [
  [320, 640],
  [320, 700],
  [360, 640],
  [375, 667],
]) {
  test(`the answer never covers the line that the keyboard is on at ${width} x ${height}`, async ({ page }) => {
    await open(page, { width, height });
    const all = await lines(page).all();
    const expectAboveAnswer = async (index: number) => {
      await expect(all[index]).toBeFocused();
      const [top, covered] = await all[index].evaluate((line) => {
        const row = line.closest("tr")!.getBoundingClientRect();
        return [row.top, row.bottom - document.querySelector(".answer-slip")!.getBoundingClientRect().top];
      });
      expect(top, `top of line ${index}`).toBeGreaterThanOrEqual(-0.5);
      expect(covered, `line ${index} under the answer`).toBeLessThanOrEqual(0.5);
    };

    // The first press makes the answer stick, over a line at the foot of the window.
    await sampleButton(page).focus();
    await page.keyboard.press("Tab");
    await all[0].evaluate((line) => scrollBy(0, line.closest("tr")!.getBoundingClientRect().bottom - innerHeight));
    await page.keyboard.press("Enter");
    await expectAboveAnswer(0);

    await page.evaluate(() => scrollTo(0, 0));
    await sampleButton(page).focus();
    for (const index of all.keys()) {
      await page.keyboard.press("Tab");
      await expectAboveAnswer(index);
    }
    await page.getByRole("button", { name: "Show all four" }).focus();
    for (const index of [...all.keys()].reverse()) {
      await page.keyboard.press("Shift+Tab");
      await expectAboveAnswer(index);
    }
  });
}

for (const [width, height, fontSize] of [
  [320, 640, 16],
  [390, 600, 16],
  [320, 640, 32],
  [390, 844, 32],
]) {
  test(`the line that the keyboard is on is whole at ${width} x ${height} with ${fontSize} px text, where no answer sticks`, async ({
    page,
  }) => {
    await open(page, { width, height }, fontSize);
    const all = await lines(page).all();
    const expectWhole = async (index: number) => {
      await expect(all[index]).toBeFocused();
      const [top, below] = await all[index].evaluate((line) => {
        const row = line.closest("tr")!.getBoundingClientRect();
        return [row.top, row.bottom - innerHeight];
      });
      expect(top, `top of line ${index}`).toBeGreaterThanOrEqual(-0.5);
      expect(below, `line ${index} below the window`).toBeLessThanOrEqual(0.5);
    };

    await sampleButton(page).focus();
    for (const index of all.keys()) {
      await page.keyboard.press("Tab");
      await expectWhole(index);
    }
    await page.getByRole("button", { name: "Show all four" }).focus();
    for (const index of [...all.keys()].reverse()) {
      await page.keyboard.press("Shift+Tab");
      await expectWhole(index);
    }
  });
}

/** How many words of an element are broken over two lines. */
const brokenWords = (element: Locator) =>
  element.evaluate((target) => {
    const text = target.firstChild!;
    return Array.from(text.textContent!.matchAll(/\S+/g)).filter(({ 0: word, index }) => {
      const range = document.createRange();
      range.setStart(text, index);
      range.setEnd(text, index + word.length);
      return range.getClientRects().length > 1;
    }).length;
  });

test("no heading breaks a word at 320 px with doubled text", async ({ page }) => {
  await open(page, { width: 320, height: 700 }, 32);
  for (const name of ["Duplicate charge", "Insurance mismatch", "Questions"]) {
    expect(await brokenWords(page.getByRole("heading", { name, exact: true })), name).toBe(0);
  }
});

test("headings keep their size and place at 320 px with normal text", async ({ page }) => {
  await open(page, { width: 320, height: 700 });
  await expect(page.getByRole("heading", { name: "Questions", exact: true })).toHaveCSS("font-size", "28px");
  const badge = (await page.locator(".check-head .badge").first().boundingBox())!;
  const heading = (await page.locator(".check-head h3").first().boundingBox())!;
  expect(badge.x + badge.width).toBeLessThanOrEqual(heading.x);
});

test("the high-price chart's dashed line runs through no amount", async ({ page }) => {
  await open(page, PHONE);
  for (const width of [320, 340, 360, 375, 390]) {
    await page.setViewportSize({ width, height: 844 });
    const price = page.locator(".price");
    await price.evaluate((chart) => chart.scrollIntoView({ block: "center", behavior: "instant" }));
    const crossed = await price.evaluate((chart) => {
      const line = getComputedStyle(chart, "::after");
      const frame = chart.getBoundingClientRect();
      const x = frame.left + parseFloat(line.left) + 1;
      const top = frame.top + parseFloat(line.top);
      const bottom = frame.bottom - parseFloat(line.bottom);
      return Array.from(chart.querySelectorAll("b, .limit"))
        .filter((label) => {
          const area = label.getBoundingClientRect();
          if (x < area.left || x > area.right || bottom <= area.top || top >= area.bottom) return false;
          // The line may only pass behind the label. A hit on the line is a hit on the chart.
          const y = (Math.max(area.top, top) + Math.min(area.bottom, bottom)) / 2;
          return !label.contains(document.elementFromPoint(x, y));
        })
        .map((label) => label.textContent);
    });
    expect(crossed, `at ${width}`).toEqual([]);
  }
});

test("How it works and the bill's answer use the same words for how sure the app is", async ({ page }) => {
  await open(page, PHONE);
  await lines(page).nth(7).click();
  await expect(answer(page).getByRole("term")).toHaveText(["In question", "How sure we are"]);
  await expect(answer(page).getByRole("definition")).toHaveText(["Amount not known", "Low"]);
  await expect(page.locator("#how")).toContainText("the amount in question and how sure we are.");
});

test("a bill that is opening stays in view and keeps the page still when the menu closes", async ({ page }) => {
  await failingCases(page);
  await page.clock.install();
  await open(page, PHONE);
  await menuButton(page).click();
  const still = [await scroll(page), await billTop(page)];
  await headerButton(page).click();
  await expect(headerButton(page)).toHaveText("Opening the bill…");
  expect([await scroll(page), await billTop(page)]).toEqual(still);

  await menuButton(page).click();
  await expect(menuButton(page)).toHaveAttribute("aria-expanded", "false");
  await expect(headerButton(page)).toBeInViewport({ ratio: 1 });
  expect(await isInSight(headerButton(page))).toBe(true);
  await expect(closeButton(page)).toHaveCount(0);
  await expect(page.getByText(WAKING).filter({ visible: true })).toHaveCount(0);
  await expectAccessible(page);
});

test("on a wide window there is no message box while a bill is opening", async ({ page }) => {
  await failingCases(page);
  await open(page, DESKTOP);
  await headerButton(page).click();
  await expect(headerButton(page)).toHaveText("Opening the bill…");
  await expect(page.locator(".site .pop")).toHaveCSS("position", "static");
  expect((await page.locator(".site .pop").boundingBox())!.width).toBe(0);
});

test("trying again from the header's message keeps the focus and the place", async ({ page }) => {
  const fail = await failingCases(page);
  await open(page, PHONE);
  await pressHeader(page);
  await menuButton(page).click();
  await fail();
  await page.locator("#checks").evaluate((section) => section.scrollIntoView({ behavior: "instant" }));
  const before = await scroll(page);
  await headerButton(page).focus();
  await page.keyboard.press("Enter");
  await expect(headerButton(page)).toHaveText("Opening the bill…");
  await expect(headerButton(page)).toBeFocused();
  expect(await scroll(page)).toBe(before);
  await fail();
  await expect(headerButton(page)).toBeFocused();
  expect(await scroll(page)).toBe(before);
});

for (const [name, heading] of SECTIONS) {
  test(`the header's box never covers the heading of ${name}, chosen while a bill opens`, async ({ page }) => {
    const fail = await failingCases(page);
    await page.clock.install();
    await open(page, PHONE);
    await pressHeader(page);
    await link(page, name).click();
    await expect(page).toHaveURL(/#/);
    const target = page.getByRole("heading", { level: 2, name: heading });
    const expectBelowBox = async () => {
      await expect(box(page)).toBeVisible();
      await expect(target).toBeInViewport({ ratio: 1 });
      const covering = (await box(page).boundingBox())!;
      expect((await target.boundingBox())!.y).toBeGreaterThanOrEqual(covering.y + covering.height);
    };
    await expectBelowBox();
    await page.clock.fastForward(5_000);
    await expect(page.getByRole("banner").getByText(WAKING)).toBeVisible();
    await expectBelowBox();
    await fail();
    await expectBelowBox();
  });
}

/** A failure shown with the menu closed, after a section link or with the Menu button. */
async function closedMenuFailure(page: Page, section?: string) {
  const fail = await failingCases(page);
  await open(page, PHONE);
  await pressHeader(page);
  if (section) await link(page, section).click();
  else await menuButton(page).click();
  await fail();
}

test("Close returns the focus to a section without scrolling", async ({ page }) => {
  await closedMenuFailure(page, "What we check");
  await expect(page.locator("#checks")).toBeFocused();
  const before = await scroll(page);
  await closeButton(page).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#checks")).toBeFocused();
  expect(await scroll(page)).toBe(before);
});

test("Close returns the focus to a line partly under the answer without scrolling", async ({ page }) => {
  await closedMenuFailure(page);
  await lines(page).first().click();
  const line = lines(page).nth(7);
  await line.focus();
  // The answer covers the foot of the line's row, but not the line's text.
  await line.evaluate((element) => {
    const covered = document.querySelector(".answer-slip")!.getBoundingClientRect().top;
    scrollBy(0, element.getBoundingClientRect().bottom - covered);
  });
  const before = await scroll(page);
  await closeButton(page).evaluate((close: HTMLElement) => close.focus({ preventScroll: true }));
  await page.keyboard.press("Enter");
  await expect(line).toBeFocused();
  expect(await scroll(page)).toBe(before);
});

test("Close leaves the focus in view after a section link and a second opening of the menu", async ({ page }) => {
  const fail = await failingCases(page);
  await open(page, PHONE);
  await pressHeader(page);
  await fail();
  await link(page, "Privacy").click();
  await expect(page).toHaveURL(`${WEB_URL}/#privacy`);
  await menuButton(page).click();
  const before = await scroll(page);
  await closeButton(page).click();
  await expect(closeButton(page)).toHaveCount(0);
  expect(await scroll(page)).toBe(before);
  // The menu and its button have left the window with the header. The jump left the section before
  // Privacy across the middle, under the room that it reserves for the message.
  await expect(page.locator("#checks")).toBeFocused();
  expect(await isInSight(page.locator("#checks"))).toBe(true);
});

test("Close passes the focus to a section above one that cannot take it", async ({ page }) => {
  await closedMenuFailure(page, "What we check");
  // The last call follows the questions and cannot take the focus.
  await page.locator("#questions").evaluate((section) => {
    scrollTo({ top: scrollY + section.getBoundingClientRect().bottom - 300, behavior: "instant" });
  });
  const before = await scroll(page);
  await closeButton(page).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#questions")).toBeFocused();
  expect(await scroll(page)).toBe(before);
});

test("a message that goes on below its box says so, until its end", async ({ page }) => {
  const fail = await failingCases(page);
  await open(page, { width: 320, height: 700 }, 32);
  await pressHeader(page);
  await menuButton(page).click();
  await fail();
  const hidden = () => box(page).evaluate((nav) => nav.scrollHeight - nav.scrollTop - nav.clientHeight);
  expect(await hidden()).toBeGreaterThan(1);
  const expectStripAtFoot = async () => {
    await expect(strip(page)).toBeVisible();
    const [outer, inner] = [(await box(page).boundingBox())!, (await strip(page).boundingBox())!];
    expect(Math.abs(outer.y + outer.height - (inner.y + inner.height))).toBeLessThanOrEqual(1.5);
    await expect(strip(page)).toHaveCSS("pointer-events", "none");
  };
  await expectStripAtFoot();
  await expectAccessible(page);
  await box(page).evaluate((nav) => (nav.scrollTop = 40));
  await expectStripAtFoot();
  await box(page).evaluate((nav) => (nav.scrollTop = nav.scrollHeight));
  await expect(strip(page)).toBeHidden();

  // The open menu, taller than its room.
  await menuButton(page).click();
  await box(page).evaluate((nav) => (nav.scrollTop = 0));
  await expectStripAtFoot();
});

test("a message that fits its box has no strip", async ({ page }) => {
  await closedMenuFailure(page);
  await expect(strip(page)).toBeHidden();
});

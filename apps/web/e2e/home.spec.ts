import { spawn } from "node:child_process";
import { createServer, type RequestListener } from "node:http";
import type { AddressInfo } from "node:net";
import type { Page } from "@playwright/test";
import { SAMPLE_AREA_ID } from "../src/lib/focus";
import { money } from "../src/lib/words";
import {
  API_URL,
  WEB_URL,
  WEB_WITH_WAKING_API_URL,
} from "../playwright.config";
import { bill, eob, findings } from "./sample-results";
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
const HEADLINE = "See what to question on a hospital bill";
const TITLE = "medbill-audit: see what to question on a hospital bill";
const DESKTOP = { width: 1440, height: 900 };

/** The amount of the sample's answer key, as a note states it. */
function inQuestion(check: (typeof findings)[number]["check"]) {
  const amount = findings.find((finding) => finding.check === check)!.amountCents;
  return amount === undefined ? "Amount not known" : money(amount);
}

const SURE = {
  high: "High. The documents show this clearly.",
  medium: "Medium. It is worth asking about.",
  low: "Low. There may be a good reason for it.",
};

const KINDS = [
  {
    name: "Duplicate charge",
    note: "The chest image is listed twice",
    explanation: "Both lines have the same code, date, time and price. One of them may be a mistake.",
    amount: inQuestion("duplicate_charge"),
    sure: SURE.high,
    lines: 2,
  },
  {
    name: "Insurance mismatch",
    note: "The bill asks for more than the insurance says is owed",
    explanation: "The bill asks the patient to pay $652.00. The insurance statement says $412.00.",
    amount: inQuestion("eob_mismatch"),
    sure: SURE.high,
    lines: 1,
  },
  {
    name: "High price",
    note: "The first hour of IV fluid has a high price",
    explanation:
      "It is charged at more than three times the reference price. That is not proof of an error, but the hospital can explain it.",
    amount: inQuestion("high_price"),
    sure: SURE.low,
    lines: 1,
  },
  {
    name: "Code conflict",
    note: "The electrolyte test may already be included",
    explanation: "The metabolic blood panel includes this test, so the two are not normally charged together.",
    amount: inQuestion("code_conflict"),
    sure: SURE.medium,
    lines: 2,
  },
];

const kind = (page: Page, name: string) => page.getByRole("radio", { name, exact: true });
/** A kind is pressed on its label; the radio button itself is not visible. */
const choose = (page: Page, name: string) => page.locator("label.kind", { hasText: name }).click();
const openButton = (page: Page) => page.getByRole("button", { name: /^Check this sample bill/ });

/**
 * A web server and an API of one test's own, on ports the system picks. The
 * test can take that API up and down without another test seeing it.
 */
async function startWebWithApi(answer: RequestListener) {
  const api = createServer(answer);
  await new Promise<void>((resolve) => api.listen(0, resolve));
  const web = spawn(process.execPath, [require.resolve("next/dist/bin/next"), "start", "--port", "0"], {
    env: { ...process.env, API_URL: `http://localhost:${(api.address() as AddressInfo).port}` },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let errors = "";
  web.stderr.on("data", (chunk) => (errors += chunk));
  const stop = () => {
    web.kill();
    api.closeAllConnections();
    api.close();
  };
  const url = await new Promise<string>((resolve, reject) => {
    let output = "";
    web.stdout.on("data", (chunk) => {
      output += chunk;
      const [found] = /http:\/\/localhost:\d+/.exec(output) ?? [];
      if (found && output.includes("Ready")) resolve(found);
    });
    web.on("exit", () => reject(new Error(`The web server stopped: ${output}`)));
  });
  return { url, stop, errors: () => errors };
}

/** The marked lines of the example that are highlighted as chosen, by their text. */
function chosenLines(page: Page) {
  return page.locator(".example-paper .marked").evaluateAll((lines) =>
    lines
      .filter((line) => {
        const cell = line.querySelector("td:not(.gutter)") ?? line;
        return getComputedStyle(cell).backgroundColor === "rgb(255, 223, 87)";
      })
      .map((line) => line.textContent),
  );
}

for (const size of [PHONE, DESKTOP]) {
  test(`the sample can be opened from the first screen at ${size.width} px`, async ({ page, openCase }) => {
    await page.setViewportSize(size);
    await page.goto(WEB_URL);
    await expect(page).toHaveTitle(TITLE);
    const button = page.getByRole("button", {
      name: "Check this sample bill: Emergency visit with chest image",
    });
    for (const part of [
      page.getByRole("heading", { level: 1, name: HEADLINE }),
      page.getByText("For patients and the people helping them."),
      button,
    ]) {
      await expect(part).toBeInViewport({ ratio: 1 });
    }
    await expect(page.getByText("Emergency visit with chest image. An itemized emergency bill")).toBeVisible();
    await openCase();
    await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
  });
}

test("the example offers four kinds, each described by its note", async ({ page }) => {
  await page.goto(WEB_URL);
  const radios = page.getByRole("radiogroup", { name: /^Four kinds of possible errors/ }).getByRole("radio");
  await expect(radios).toHaveCount(KINDS.length);
  for (const [index, { name, note, explanation, amount, sure }] of KINDS.entries()) {
    await expect(radios.nth(index)).toHaveAccessibleName(name);
    await expect(radios.nth(index)).toHaveAccessibleDescription(
      `${note} ${explanation} In question ${amount} How sure we are ${sure}`,
    );
  }
  await expect(radios.first()).toBeChecked();
});

test("choosing a kind highlights only its lines and shows only its note", async ({ page }) => {
  await page.goto(WEB_URL);
  const lines = [
    /Chest image, two views/,
    /Amount you owe/,
    /IV fluid, first hour/,
    /Metabolic blood panel|Single electrolyte test/,
  ];
  for (const [index, chosen] of KINDS.entries()) {
    await choose(page, chosen.name);
    const highlighted = await chosenLines(page);
    expect(highlighted).toHaveLength(chosen.lines);
    for (const line of highlighted) expect(line).toMatch(lines[index]);
    await expect(page.getByRole("heading", { level: 3 })).toHaveText([chosen.note]);
    await expect(page.locator(".kind-note:visible")).toContainText(chosen.amount);
    await expect(page.locator(".kind-note:visible")).toContainText(chosen.sure);
  }
});

test("pressing a marked line chooses its kind without moving the page", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await page.goto(WEB_URL);
  // The list moves the page when it arrives.
  await expect(openButton(page)).toBeVisible();
  const table = page.getByRole("table", { name: "Lines of a fictional hospital bill" });
  await expect(table.getByRole("row", { name: /^1 ?, marked: .*Chest image, two views/ })).toHaveCount(2);
  for (const [text, name] of [
    ["IV fluid, first hour", "High price"],
    ["Single electrolyte test", "Code conflict"],
    ["Amount you owe", "Insurance mismatch"],
    ["Chest image, two views", "Duplicate charge"],
  ]) {
    const line = page.locator(".example-paper .marked", { hasText: text }).first();
    // At the bottom of the window, so that the kinds are out of sight below it.
    await line.evaluate((element) => element.scrollIntoView({ block: "end" }));
    await expect(kind(page, name)).not.toBeInViewport();
    const before = await page.evaluate(() => scrollY);
    // The label of the mark covers the line, so this is what a finger would hit.
    await line.click({ position: { x: 150, y: 8 } });
    await expect(kind(page, name)).toBeChecked();
    expect(await page.evaluate(() => scrollY)).toBe(before);
  }
});

test.describe("on a touch screen", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: PHONE });

  test("tapping a marked line chooses its kind without moving the page", async ({ page }) => {
    await page.goto(WEB_URL);
    await expect(openButton(page)).toBeVisible();
    for (const [text, name] of [
      ["IV fluid, first hour", "High price"],
      ["Single electrolyte test", "Code conflict"],
    ]) {
      const line = page.locator(".example-paper .marked", { hasText: text });
      await line.evaluate((element) => element.scrollIntoView({ block: "end" }));
      const before = await page.evaluate(() => scrollY);
      await line.tap({ position: { x: 150, y: 8 } });
      await expect(kind(page, name)).toBeChecked();
      expect(await page.evaluate(() => scrollY)).toBe(before);
    }
  });
});

test("the example repeats sample er-001", async ({ page }) => {
  await page.setViewportSize(DESKTOP);
  await page.goto(WEB_URL);
  const paper = page.locator(".example-paper");
  for (const text of [bill.provider!, `Account: ${bill.accountNumber}`, `Statement date: ${bill.statementDate}`]) {
    await expect(paper.getByText(text, { exact: true })).toBeVisible();
  }
  const rows = await paper
    .locator("tbody tr")
    .evaluateAll((rows) =>
      rows.map((row) => Array.from(row.querySelectorAll("td:not(.gutter)"), (cell) => cell.textContent)),
    );
  expect(rows).toEqual(
    bill.lines.map((line) => [
      line.serviceDate,
      line.serviceTime ?? "",
      line.code,
      line.modifiers?.join(" ") ?? "",
      line.description,
      String(line.units),
      money(line.chargeCents!),
    ]),
  );
  const { chargesCents, adjustmentsCents, insurancePaidCents, patientDueCents } = bill.totals;
  await expect(paper.locator(".total dd")).toHaveText(
    [chargesCents, adjustmentsCents, insurancePaidCents, patientDueCents].map((cents) => money(cents!)),
  );
  await expect(page.locator(".kind-note dd:first-of-type")).toHaveText(KINDS.map(({ amount }) => amount));
  await expect(page.locator(".kind-note").nth(1)).toContainText(
    `pay ${money(patientDueCents!)}. The insurance statement says ${money(eob.patientOwesCents!)}.`,
  );
});

for (const [width, columns] of [
  [640, ["Date", "Time", "Code", "Description", "Units", "Charge"]],
  [1024, ["Time", "Description", "Charge"]],
  [1199, ["Time", "Description", "Charge"]],
  [1200, ["Date", "Time", "Code", "Mod", "Description", "Units", "Charge"]],
] as const) {
  test(`the bill at ${width} px has ${columns.length} columns and keeps dates and codes whole`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto(WEB_URL);
    const table = page.getByRole("table", { name: "Lines of a fictional hospital bill" });
    await expect(table.locator("th:visible")).toHaveText([...columns]);
    const broken = await table.locator("td").evaluateAll((cells) =>
      cells
        .map((cell) => cell.textContent ?? "")
        .filter((text, index) => {
          if (!/^(\d{4}-\d{2}-\d{2}|DEMO-\d+)$/.test(text)) return false;
          const range = document.createRange();
          range.selectNodeContents(cells[index]);
          return range.getClientRects().length > 1;
        }),
    );
    expect(broken).toEqual([]);
  });
}

for (const size of [PHONE, DESKTOP]) {
  test(`the bill does not move when the sample is opened at ${size.width} px`, async ({ page }) => {
    // Held, so that the page can be looked at while it opens.
    await page.route(CASES, () => {});
    await page.route("**/v1/sessions", () => {});
    await page.setViewportSize(size);
    await page.goto(WEB_URL);
    await expect(openButton(page)).toBeVisible();
    const top = () => page.locator(".example-paper").evaluate((paper) => paper.getBoundingClientRect().top);
    const before = await top();
    await openButton(page).click();
    await expect(page.getByRole("button", { name: /^Opening the bill/ })).toBeVisible();
    expect(await top()).toBe(before);
  });
}

test("the page says what happens next and what the app cannot do", async ({ page }) => {
  await page.goto(WEB_URL);
  const next = page.getByRole("region", { name: "What happens when you open the sample" });
  await expect(next.getByRole("term")).toHaveText(["You see the papers", "The app checks them", "You get notes"]);
  for (const text of [
    "These are possible errors, not proof",
    "This is not medical or legal advice.",
    "You cannot upload your own bill",
    "The bills, the hospital and the billing codes are fictional.",
    "What you open is deleted after 7 days",
    "Until then, a closed tab may be reopened in this browser, so take care on a shared computer.",
  ]) {
    await expect(page.getByRole("region", { name: "Good to know first" })).toContainText(text);
  }
  await expect(page.getByText(/only this (browser )?tab/i)).toHaveCount(0);
  await expect(page.getByText("are fictional. This is not medical or legal advice")).toBeVisible();

  // Until the list has arrived there is no button to reach.
  await expect(openButton(page)).toBeVisible();
  await page.getByRole("link", { name: "Go to the sample bill" }).click();
  await expect(page.locator(`#${SAMPLE_AREA_ID}`)).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(openButton(page)).toBeFocused();
});

test("each kind can be chosen and the sample opened with the keyboard alone", async ({ page }) => {
  await page.goto(WEB_URL);
  await expect(openButton(page)).toBeVisible();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await expect(openButton(page)).toBeFocused();
  await page.keyboard.press("Tab");
  for (const [index, { name }] of KINDS.entries()) {
    if (index > 0) await page.keyboard.press("ArrowDown");
    await expect(kind(page, name)).toBeFocused();
    await expect(kind(page, name)).toBeChecked();
    await expect(page.locator("label.kind", { hasText: name })).toBeInViewport();
  }
  await page.keyboard.press("Tab");
  await expect(page.getByRole("link", { name: "Go to the sample bill" })).toBeFocused();
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Shift+Tab");
  await page.keyboard.press("Enter");
  await page.waitForURL(/\/cases\//);
});

// At both sizes some kinds are below the window when the bill is in it.
for (const size of [
  { width: 768, height: 1024 },
  { width: 1024, height: 500 },
]) {
  test(`a kind chosen with the keyboard is in view at ${size.width} px, with the mouse on the bill`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.goto(WEB_URL);
    await openButton(page).focus();
    await page.locator(".example-paper").hover({ position: { x: 100, y: 20 } });
    await page.keyboard.press("Tab");
    for (const [index, { name }] of KINDS.entries()) {
      if (index > 0) await page.keyboard.press("ArrowDown");
      await expect(kind(page, name)).toBeFocused();
      await expect(page.locator("label.kind", { hasText: name })).toBeInViewport({ ratio: 1 });
    }
  });
}

test("Back returns from the sample to the home page after the link to it was used", async ({
  page,
  // Deletes the case that the button opens.
  openCase,
}) => {
  void openCase;
  await page.setViewportSize(PHONE);
  await page.goto(WEB_URL);
  await expect(openButton(page)).toBeVisible();
  const link = page.getByRole("link", { name: "Go to the sample bill" });
  // The second time, the address already ends in the link's "#".
  for (let press = 1; press <= 2; press++) {
    await link.scrollIntoViewIfNeeded();
    await expect(openButton(page)).not.toBeInViewport();
    await link.click();
    await expect(openButton(page)).toBeInViewport({ ratio: 1 });
    await expect(page.locator(`#${SAMPLE_AREA_ID}`)).toBeFocused();
  }
  await page.keyboard.press("Tab");
  await expect(openButton(page)).toBeFocused();
  await openButton(page).click();
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
  await page.goBack();
  await expect(page.getByRole("heading", { level: 1, name: HEADLINE })).toBeVisible();
});

test("the home page passes the accessibility rules with each kind chosen", async ({ page }) => {
  await page.goto(WEB_URL);
  await expect(openButton(page)).toBeVisible();
  for (const size of [PHONE, DESKTOP]) {
    await page.setViewportSize(size);
    for (const { name } of KINDS) {
      await choose(page, name);
      await expectAccessible(page);
    }
  }
});

for (const [name, size] of [
  ["at 320 px", { width: 320, height: 700 }],
  ["at 200% zoom in a 1280 px window", { width: 640, height: 360 }],
] as const) {
  test(`nothing is cut off ${name}`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.goto(WEB_URL);
    await expect(openButton(page)).toBeVisible();
    for (const { name } of KINDS) {
      await choose(page, name);
      expect(
        await page.evaluate(() => ({
          page: document.documentElement.scrollWidth,
          cutOff: Array.from(document.querySelectorAll<HTMLElement>("body *:not(.sr-only, .sr-only *)"))
            .filter(
              (element) =>
                element.getBoundingClientRect().right > innerWidth + 0.5 ||
                (element.clientWidth > 0 && element.scrollWidth > element.clientWidth + 1),
            )
            .map((element) => element.outerHTML.slice(0, 80)),
        })),
      ).toEqual({ page: size.width, cutOff: [] });
    }
  });
}

test("nothing moves when the device asks for reduced motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(WEB_URL);
  await expect(openButton(page)).toBeVisible();
  const moving = () =>
    page.evaluate(() => ({
      animations: document.getAnimations().length,
      transitions: Array.from(document.querySelectorAll("*")).filter(
        (element) => !/^0s(, 0s)*$/.test(getComputedStyle(element).transitionDuration),
      ).length,
    }));
  expect(await moving()).toEqual({ animations: 0, transitions: 0 });
  for (const { name } of KINDS) {
    await choose(page, name);
    expect(await moving()).toEqual({ animations: 0, transitions: 0 });
  }
});

test("the home page asks nothing of other sites", async ({ page }) => {
  const origins = new Set<string>();
  page.on("request", (request) => origins.add(new URL(request.url()).origin));
  await page.goto(WEB_URL);
  for (const { name } of KINDS) await choose(page, name);
  await expect(openButton(page)).toBeVisible();
  await page.waitForLoadState("networkidle");
  // The shared page fixture fails the test on any content security policy error.
  expect([...origins].filter((origin) => origin !== WEB_URL && origin !== API_URL)).toEqual([]);
});

test("a first visitor learns why the sample takes long", async ({ page }) => {
  await page.goto(WEB_WITH_WAKING_API_URL, { waitUntil: "commit" });
  await expect(page.getByText("Loading the sample bill…")).toBeVisible();
  await expect(page.getByText("may be waking up")).toBeHidden();
  await page.getByRole("link", { name: "Go to the sample bill" }).click();
  await expectWakingNotice(page);
  await expect(page.getByRole("button", { name: /Second sample/ })).toBeVisible({ timeout: 15_000 });
  // The list arrived under the visitor, who keeps their place.
  await expect(page.locator(`#${SAMPLE_AREA_ID}`)).toBeFocused();
  await page.keyboard.press("Tab");
  await expect(page.getByRole("button", { name: /First sample/ })).toBeFocused();
});

test("only one sample can be opened at a time", async ({ page }) => {
  const sessions: string[] = [];
  page.on("request", (request) => {
    if (request.url().endsWith("/v1/sessions")) sessions.push(request.method());
  });
  await page.goto(WEB_WITH_WAKING_API_URL, { waitUntil: "commit" });
  const second = page.getByRole("button", { name: /^Check this sample bill.*Second sample/ });
  await expect(second).toBeVisible({ timeout: 15_000 });
  await page.getByRole("button", { name: /^Check this sample bill.*First sample/ }).click();
  await expect(page.getByRole("button", { name: /^Opening the bill.*First sample/ })).toBeVisible();
  await expect(second).toBeDisabled();
  await second.click({ force: true });
  await expect(page.getByRole("button", { name: /^Opening the bill/ })).toHaveCount(1);
  expect(sessions).toEqual(["POST"]);
});

test("a visitor is told when the sample cannot be loaded, and can try again", async ({ page }) => {
  let isUp = false;
  let failure: "drop" | "500" | "no list" = "drop";
  let answerNow = () => {};
  const held = new Promise<void>((resolve) => (answerNow = resolve));
  const web = await startWebWithApi((request, response) => {
    // Down: the connection drops without an answer, or the answer is an error.
    if (!isUp && failure === "drop") return void request.socket.destroy();
    if (!isUp && failure === "500") return void response.writeHead(500).end();
    if (!isUp) return void response.writeHead(200, { "Content-Type": "application/json" }).end("{}");
    // Up, and slow about its first answer.
    void held.then(() => {
      response.setHeader("Content-Type", "application/json");
      response.end(
        JSON.stringify({ samples: [{ id: "one", title: "Late sample", description: "Made up.", hasEob: false }] }),
      );
    });
  });
  try {
    await page.goto(web.url);
    const message = page.getByRole("alert").filter({ hasText: "The sample bill could not be loaded" });
    const tryAgain = page.getByRole("button", { name: "Try again" });
    await expect(message).toBeVisible();
    await expect(page).toHaveTitle(TITLE);
    await choose(page, "High price");
    await expect(page.getByRole("heading", { level: 3 })).toHaveText(["The first hour of IV fluid has a high price"]);
    await expectAccessible(page);

    await expect.poll(web.errors).toContain("The sample list could not be loaded: TypeError");

    // Still down.
    failure = "500";
    const answer = page.waitForResponse((response) => response.url().startsWith(web.url));
    await tryAgain.click();
    await (await answer).finished();
    await expect(message).toBeVisible();
    await expect(page).toHaveTitle(TITLE);
    await expect.poll(web.errors).toContain("The sample list could not be loaded: status 500");

    // An answer, but without the list.
    failure = "no list";
    await tryAgain.click();
    await expect.poll(web.errors).toContain("The sample list could not be loaded: status 200");
    await expect(message).toBeVisible();

    isUp = true;
    await tryAgain.click();
    await expect(page.locator(`#${SAMPLE_AREA_ID}`)).toBeFocused();
    await expect(page.getByRole("status").filter({ hasText: "Loading the sample bill…" })).toBeVisible();
    await expect(page.getByText("may be waking up")).toBeHidden();
    await expectWakingNotice(page);
    answerNow();
    await expect(openButton(page)).toHaveAccessibleName("Check this sample bill: Late sample");
    await expect(page.getByRole("status").filter({ hasText: "Late sample" })).toHaveCount(1);
    await expect(message).toBeHidden();
  } finally {
    web.stop();
  }
});

test("a page that cannot be shown says so, and can be tried again", async ({ page }) => {
  // A list that is not a list: the API answers, and the page cannot show it.
  const web = await startWebWithApi((request, response) => {
    response.setHeader("Content-Type", "application/json");
    response.end(JSON.stringify({ samples: {} }));
  });
  try {
    await page.goto(web.url);
    const message = page.getByText("The service may still be starting");
    await expect(message).toBeVisible();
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
    const answer = page.waitForResponse((response) => response.url().startsWith(web.url));
    await page.getByRole("button", { name: "Try again" }).click();
    await expectFocusOnContent(page);
    await (await answer).finished();
    await expect(page).toHaveTitle("The service did not answer | medbill-audit");
    await expect(message).toBeVisible();
    const titles = await page.evaluate(() => [...(window as unknown as { titles: Set<string> }).titles]);
    expect(titles).not.toContain("");
    await expect(page.getByText("This is not medical or legal advice")).toBeVisible();
    await expectAccessible(page);
  } finally {
    web.stop();
  }
});

test("an unknown address says so and leads back", async ({ page }) => {
  await page.goto(`${WEB_URL}/nothing-here`);
  await expect(page.getByRole("heading", { name: "There is no page" })).toBeVisible();
  await expect(page.getByText("This is not medical or legal advice")).toBeVisible();
  await page.getByRole("link", { name: "See the sample bills" }).click();
  await expect(page.getByRole("heading", { name: HEADLINE })).toBeVisible();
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
  await page.getByRole("button", { name: /^Check this sample bill/ }).click();
  await expect(page.getByText("the service did not answer")).toBeVisible();
  await expect(openButton(page)).toBeEnabled();
  await expectAccessible(page);

  await page.unroute(CASES);
  await openCase();
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
});

test("a visitor who opened too many bills is asked to come back", async ({ page }) => {
  // The daily limit is high, so its answer is put in the API's place.
  await page.route(CASES, (route) =>
    route.fulfill({
      status: 429,
      headers: { "Access-Control-Allow-Origin": WEB_URL },
      json: { code: "too_many_requests", message: "Too many requests." },
    }),
  );
  await page.goto(WEB_URL);
  await openButton(page).click();
  await expect(page.getByRole("alert").filter({ hasText: "opened many bills today" })).toBeVisible();
  await expect(openButton(page)).toBeEnabled();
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
  await page.getByRole("button", { name: /^Check this sample bill/ }).click();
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

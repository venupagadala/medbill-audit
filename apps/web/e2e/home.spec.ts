// What the home page shows and says, and how it is used.
import { readFileSync } from "node:fs";
import type { Locator, Page } from "@playwright/test";
import { money } from "../src/lib/words";
import { API_URL, WEB_URL } from "../playwright.config";
import { answer, DESKTOP, game, HEADLINE, lines, openButtons } from "./home-page";
import { bill, eob, findings, saved, source } from "./sample-results";
import { expect, expectAccessible, PHONE, sampleButton, test } from "./support";

const codes: { codes: { code: string; referencePriceCents: number | null }[] } = JSON.parse(
  readFileSync(`${__dirname}/../../../data/codeset/codes.json`, "utf8"),
);

const CMS = "https://www.cms.gov/initiatives/your-patient-rights/medical-bill-rights/get-help/guides-resources/";

/** The number of each possible error on the page, by its check. */
const MARK = { duplicate_charge: 1, eob_mismatch: 2, high_price: 3, code_conflict: 4 };

const bloodCounts = "The blood count is on the bill twice. The times differ, 18:45 and 22:10, and";
/** What each place of the bill answers, from top to bottom. */
const PLACES = [
  { mark: 0, title: "Not marked", text: "This visit is listed once. Its price is 1.5 times" },
  { mark: 4, title: "Possible code conflict", text: "The metabolic blood panel already includes" },
  { mark: 4, title: "Possible code conflict", text: "The metabolic blood panel already includes" },
  { mark: 0, title: "Not marked, but a good question", text: `${bloodCounts} the second line has a code` },
  { mark: 0, title: "Not marked, but a good question", text: `${bloodCounts} this line has a code` },
  { mark: 1, title: "Possible duplicate charge", text: "The chest image is listed twice" },
  { mark: 1, title: "Possible duplicate charge", text: "The chest image is listed twice" },
  { mark: 3, title: "Possible high price", text: "$1,260.00 is 6 times the reference price of $210.00." },
  { mark: 0, title: "Not marked", text: "These are 2 more hours after the first one, at $97.50 each." },
  { mark: 0, title: "Not marked", text: "There is no reference price for supplies" },
  { mark: 2, title: "Possible mismatch with the insurance", text: "The bill asks for $652.00." },
];

const markedRows = (page: Page) =>
  game(page)
    .locator("tbody tr")
    .evaluateAll((rows) =>
      rows.map((row) => {
        const badge = row.querySelector(".badge")!;
        const isShown = row.classList.contains("marked") && getComputedStyle(badge).visibility === "visible";
        return isShown ? Number(badge.textContent) : 0;
      }),
    );

/** Presses every place in turn and checks its answer and the count. */
async function playThrough(page: Page, pressPlace: (index: number) => Promise<void>) {
  const found = new Set([1]);
  for (const [index, { mark, title, text }] of PLACES.entries()) {
    await pressPlace(index);
    const isLast = mark > 0 && !found.has(mark) && found.size === 3;
    if (mark) found.add(mark);
    await expect(answer(page).getByRole("heading")).toHaveText(title);
    await expect(answer(page)).toContainText(text);
    await expect(answer(page).getByText("That was the last of the four.")).toHaveCount(isLast ? 1 : 0);
    await expect(page.getByText(`${found.size} of 4 found`)).toBeVisible();
    await expect(lines(page).nth(index)).toHaveAccessibleName(
      new RegExp(mark ? `, marked ${mark}$` : ", not marked$"),
    );
    expect(await markedRows(page)).toEqual(PLACES.map((place) => (found.has(place.mark) ? place.mark : 0)));
  }
  await expect(page.getByRole("button", { name: "Show all four" })).toBeHidden();
}

test("the header leads to the sections and the sample", async ({ page }) => {
  await page.setViewportSize(DESKTOP);
  await page.goto(WEB_URL);
  const header = page.getByRole("banner");
  await expect(header.getByRole("link", { name: "medbill-audit" })).toBeVisible();
  await expect(header.getByRole("navigation").getByRole("link")).toHaveText([
    "How it works",
    "What we check",
    "Privacy",
    "Questions",
  ]);
  await expect(header.getByRole("button", { name: /^Try the sample/ })).toBeVisible();
  await expect(header.getByRole("button", { name: "Menu" })).toBeHidden();
});

test("the phone's menu opens, closes, and gives the focus back on Escape", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await page.goto(WEB_URL);
  const menu = page.getByRole("button", { name: "Menu" });
  const parts = [
    page.getByRole("banner").getByRole("link", { name: "Privacy" }),
    page.getByRole("button", { name: /^Try the sample/ }),
  ];
  for (const part of parts) await expect(part).toBeHidden();
  await menu.click();
  await expect(menu).toHaveAttribute("aria-expanded", "true");
  for (const part of parts) await expect(part).toBeVisible();
  await menu.click();
  for (const part of parts) await expect(part).toBeHidden();
  await menu.click();
  await page.keyboard.press("Tab");
  await page.keyboard.press("Escape");
  await expect(menu).toHaveAttribute("aria-expanded", "false");
  await expect(menu).toBeFocused();
});

for (const size of [PHONE, DESKTOP]) {
  test(`every section link shows its heading below the header at ${size.width} px`, async ({ page }) => {
    await page.setViewportSize(size);
    // A press on a page that is still scrolling smoothly can miss its link.
    await page.emulateMedia({ reducedMotion: "reduce" });
    await page.goto(WEB_URL);
    const header = page.getByRole("banner");
    const check = async (name: string, heading: string) => {
      const target = page.getByRole("heading", { level: 2, name: heading });
      await expect(target).toBeInViewport({ ratio: 1 });
      await expect
        .poll(async () => {
          const top = (await target.boundingBox())!.y;
          const covered = (await header.boundingBox())!;
          return top >= covered.y + covered.height;
        }, name)
        .toBe(true);
    };
    const sections = [
      ["How it works", "How it works: follow one line"],
      ["What we check", "What we check"],
      ["Privacy", "What happens with your data"],
      ["Questions", "Questions"],
    ];
    for (const [name, heading] of sections) {
      if (size === PHONE) {
        await page.evaluate(() => scrollTo({ top: 0, behavior: "instant" }));
        await page.getByRole("button", { name: "Menu" }).click();
      }
      await header.getByRole("link", { name }).click();
      await check(name, heading);
      if (size === PHONE) await expect(header.getByRole("link", { name })).toBeHidden();
    }
    for (const [name, heading] of [...sections, ["What it cannot do", "What it can and cannot do"]]) {
      // Twice: the second time the address already ends in the link's "#".
      for (let press = 0; press < 2; press++) {
        await page.getByRole("contentinfo").getByRole("link", { name, exact: true }).click();
        await check(name, heading);
      }
    }
  });
}

test("the page opens with the duplicate charge marked and explained", async ({ page }) => {
  await page.goto(WEB_URL);
  await expect(page.getByText("1 of 4 found")).toBeVisible();
  await expect(answer(page).getByRole("heading")).toHaveText("Possible duplicate charge");
  await expect(answer(page)).toContainText("$140.00");
  await expect(answer(page)).toContainText("High");
  expect(await markedRows(page)).toEqual(PLACES.map(({ mark }) => (mark === 1 ? 1 : 0)));
  await expect(lines(page)).toHaveCount(PLACES.length);
});

test("every place of the bill gives its own answer, with the mouse", async ({ page }) => {
  await page.goto(WEB_URL);
  // Beside the text: the press area covers the whole row.
  await playThrough(page, async (index) => {
    const row = game(page).locator("tbody tr").nth(index);
    const box = (await row.boundingBox())!;
    await row.click({ position: { x: box.width - 20, y: box.height / 2 } });
  });
});

/**
 * Taps a line at the foot of the window: at the very foot while no answer sticks there, and peeking
 * out from behind the answer once one does. It then stands just above the answer.
 */
async function tapAtTheFoot(page: Page, line: Locator) {
  const slip = game(page).locator(".answer-slip");
  const rowEdges = () =>
    line.evaluate((element) => {
      const { top, bottom } = element.closest("tr")!.getBoundingClientRect();
      return { top, bottom };
    });
  const isStuck = (await slip.evaluate((element) => getComputedStyle(element).position)) === "sticky";
  const row = await rowEdges();
  const foot = isStuck ? PHONE.height - (await slip.boundingBox())!.height - 10 + row.bottom - row.top : PHONE.height;
  await line.evaluate((element, to) => {
    scrollBy({ top: element.closest("tr")!.getBoundingClientRect().bottom - to, behavior: "instant" });
  }, foot);
  const box = (await line.boundingBox())!;
  await page.touchscreen.tap(box.x + 5, (await rowEdges()).top + 5);
  await expect(answer(page).getByRole("heading")).toBeInViewport({ ratio: 1 });
  const { top, bottom } = await rowEdges();
  expect(top).toBeGreaterThanOrEqual(0);
  // The smallest distance: the row ends where the answer begins.
  expect(Math.abs((await slip.boundingBox())!.y - bottom)).toBeLessThan(1);
}

test.describe("on a phone with a touch screen", () => {
  test.use({ hasTouch: true, isMobile: true, viewport: PHONE });

  for (const [where, block] of [
    ["top", "start"],
    ["middle", "center"],
    ["bottom", "end"],
  ] as const) {
    const after = block === "end" ? "stays in view above it" : "stays where it was";
    test(`a line at the ${where} of the window answers in view and ${after}`, async ({ page }) => {
      await page.goto(WEB_URL);
      await expect(sampleButton(page)).toBeVisible();
      await playThrough(page, async (index) => {
        const line = lines(page).nth(index);
        if (block === "end") return tapAtTheFoot(page, line);
        await line.evaluate((element, to) => element.scrollIntoView({ block: to, behavior: "instant" }), block);
        const before = (await line.boundingBox())!.y;
        await line.tap();
        await expect(answer(page).getByRole("heading")).toBeInViewport({ ratio: 1 });
        expect(Math.abs((await line.boundingBox())!.y - before)).toBeLessThan(1);
      });
    });
  }
});

test("Show all four marks everything and passes the focus to the answer", async ({ page }) => {
  await page.goto(WEB_URL);
  const button = page.getByRole("button", { name: "Show all four" });
  await button.click();
  await expect(page.getByText("4 of 4 found")).toBeVisible();
  await expect(answer(page).getByRole("heading")).toHaveText("All four are marked");
  await expect(answer(page)).toBeFocused();
  await expect(button).toBeHidden();
  expect(await markedRows(page)).toEqual(PLACES.map(({ mark }) => mark));
  await expect(lines(page).first()).toHaveAccessibleName(/, not marked$/);
});

test("the bill repeats sample er-001, its marks and its amounts in question", async ({ page }) => {
  await page.setViewportSize(PHONE);
  await page.goto(WEB_URL);
  await expect(game(page)).toContainText(bill.provider!);
  const rows = await game(page)
    .locator("tbody tr")
    .evaluateAll((rows) => rows.map((row) => Array.from(row.querySelectorAll("td:not(.g)"), (cell) => cell.textContent)));
  expect(rows.map(([time, code, description, charge]) => [time, code, description!.replace(/, marked \d/g, ""), charge])).toEqual([
    ...bill.lines.map((line) => [line.serviceTime ?? "", line.code, line.description, money(line.chargeCents!)]),
    ["", "", "Amount you owe", money(bill.totals.patientDueCents!)],
  ]);

  await page.getByRole("button", { name: "Show all four" }).click();
  const places = [...bill.lines.map(({ id }) => id), "due"];
  const marks = places.map((id) => {
    const finding = findings.find(({ check, lineIds }) =>
      // The insurance mismatch is about the total, which has no line.
      id === "due" ? check === "eob_mismatch" : lineIds.includes(id),
    );
    return finding ? MARK[finding.check] : 0;
  });
  expect(await markedRows(page)).toEqual(marks);

  for (const { check, amountCents, confidence } of saved.findings) {
    await lines(page).nth(marks.indexOf(MARK[check])).click();
    await expect(answer(page).getByRole("definition")).toHaveText([
      amountCents === undefined ? "Amount not known" : money(amountCents),
      new RegExp(`^${confidence}$`, "i"),
    ]);
  }
});

test("How it works shows the IV fluid line and its note as the sample has them", async ({ page }) => {
  await page.goto(WEB_URL);
  const line = source.bill.lines.find(({ code }) => code === "DEMO-401")!;
  const how = page.locator("#how");
  await expect(how.locator(".printed span:not(.nb)")).toHaveText([
    line.serviceTime!,
    line.code!,
    line.description!,
    money(line.chargeCents!),
  ]);
  await expect(how.locator(".fields dd")).toHaveText([
    line.serviceDate!,
    line.serviceTime!,
    line.code!,
    line.description!,
    String(line.units),
    money(line.chargeCents!),
    "Bill, page 1",
  ]);

  const flags = (check: string) => saved.findings.find((finding) => finding.check === check)!.lineIds;
  const answered = (check: string) => (flags(check).includes(line.id) ? "Yes" : "No");
  expect(flags("eob_mismatch")).toEqual([]);
  await expect(how.locator(".tests li").locator("b")).toHaveText([
    "Is it listed twice?",
    "Does the insurance agree?",
    "Is the price far above the reference?",
    "Does another code already include it?",
  ]);
  const answers = await how
    .locator(".tests li")
    .evaluateAll((items) =>
      items.map((item) =>
        Array.from(item.childNodes)
          .filter((node) => node.nodeType === Node.TEXT_NODE)
          .map((node) => node.textContent)
          .join("")
          .trim(),
      ),
    );
  expect(answers).toEqual([
    answered("duplicate_charge"),
    // The check compares the totals, so it answers with its mark.
    `See mark ${MARK.eob_mismatch}`,
    answered("high_price"),
    answered("code_conflict"),
  ]);
  expect(source.bill.lines.filter(({ code }) => code === line.code)).toHaveLength(1);

  const found = saved.findings.find(({ lineIds }) => lineIds.includes(line.id))!;
  const note = how.locator(".mini-note");
  await expect(note.locator("b")).toHaveText(found.title);
  await expect(note.locator("p")).toHaveText(found.explanation);
  await expect(note.locator("dd")).toHaveText([
    found.amountCents === undefined ? "Amount not known" : money(found.amountCents),
    new RegExp(`^${found.confidence}\\.`, "i"),
  ]);
});

test("the amounts beside the bill come from the statement and the reference prices", async ({ page }) => {
  await page.goto(WEB_URL);
  const reference = (code: string) => codes.codes.find((each) => each.code === code)!.referencePriceCents!;
  const line = (code: string) => bill.lines.find((each) => each.code === code)!;
  const times = (code: string) => line(code).chargeCents! / line(code).units! / reference(code);
  const sum = (field: "billedCents" | "allowedCents" | "planPaidCents") =>
    eob.lines.reduce((total, each) => total + each[field]!, 0);

  const statement = page.locator("#checks .eob-side");
  await page.locator("#checks").getByRole("radio", { name: "Insurance statement" }).check();
  await expect(statement.getByRole("definition")).toHaveText(
    [sum("billedCents"), sum("billedCents") - sum("allowedCents"), sum("planPaidCents"), eob.patientOwesCents!].map(money),
  );

  const iv = money(line("DEMO-401").chargeCents!);
  const ivReference = reference("DEMO-401");
  const checks = page.locator("#checks");
  for (const text of [
    `Charged: ${iv}`,
    `Reference: ${money(ivReference)}`,
    `Marked above ${money(ivReference * 3)}`,
    `is ${times("DEMO-401")} times its reference price`,
    `Both differ by ${money(bill.totals.patientDueCents! - eob.patientOwesCents!)}`,
  ]) {
    await expect(checks).toContainText(text);
  }
  await expect(page.locator("#how")).toContainText(
    `${iv} is ${times("DEMO-401")} times ${money(ivReference)}. The limit is 3 times.`,
  );

  // The other lines the page compares with their reference prices.
  await lines(page).first().click();
  await expect(answer(page)).toContainText(`${times("DEMO-102")} times the reference price`);
  await lines(page).nth(8).click();
  await expect(answer(page)).toContainText(
    `at ${money(line("DEMO-402").chargeCents! / line("DEMO-402").units!)} each. That is ${times("DEMO-402")} times`,
  );
  // "Most other lines are about 1.5 times theirs."
  const others = bill.lines.filter(({ code }) => code !== "DEMO-401" && reference(code!) !== null);
  for (const { code } of others) expect(times(code!)).toBeCloseTo(1.5, 0);
});

test("each step shows its own picture of the IV fluid line", async ({ page }) => {
  await page.goto(WEB_URL);
  const how = page.getByRole("region", { name: "How it works: follow one line" });
  await expect(how).toContainText("The sample was read and checked in advance.");
  const names = ["You open the sample", "The app reads the line", "It runs four checks", "You get a note"];
  const pictures = [
    "The line as the hospital printed it",
    "The same line, taken apart",
    "Four questions",
    "What you read next to the bill",
  ];
  await expect(how.getByRole("radio")).toHaveCount(names.length);
  for (const [index, name] of names.entries()) {
    await expect(how.getByRole("radio").nth(index)).toHaveAccessibleName(name);
    await how.locator("label", { hasText: name }).click();
    await expect(how.getByRole("heading", { level: 3 })).toHaveText([pictures[index]]);
  }
});

test("the four checks are explained and the insurance papers can be switched", async ({ page }) => {
  await page.goto(WEB_URL);
  const checks = page.getByRole("region", { name: "What we check" });
  await expect(checks.getByRole("heading", { level: 3 })).toHaveText([
    "Duplicate charge",
    "Insurance mismatch",
    "High price",
    "Code conflict",
  ]);
  for (const reason of [
    "A repeat can be real.",
    "The app cannot tell which paper is right.",
    "A high price is not proof of an error",
    "Some pairs are allowed",
  ]) {
    await expect(checks).toContainText(reason);
  }
  const owed = [checks.getByText("Amount you owe"), checks.getByText("Total you owe")];
  await expect(owed[0]).toBeVisible();
  await expect(owed[1]).toBeHidden();
  await checks.locator("label", { hasText: "Insurance statement" }).click();
  await expect(owed[0]).toBeHidden();
  await expect(owed[1]).toBeVisible();
});

test("the page says what happens to data, what the app cannot do and what is only planned", async ({ page }) => {
  await page.goto(WEB_URL);
  const privacy = page.getByRole("region", { name: "What happens with your data" });
  for (const text of [
    "No account and no upload",
    "What you open is deleted after 7 days. Until then, a closed tab may be reopened in this browser",
    "The app is built to leave out a patient’s name, address, birth date and member number. On an unusual bill it could miss one, which is one more reason why it does not take real bills yet.",
    "Stays in the app: every value on the bill",
    "only if a column is unclear, and only a description of the table’s columns",
  ]) {
    await expect(privacy).toContainText(text);
  }
  await expect(page.getByText(/only this (browser )?tab/i)).toHaveCount(0);
  await expect(page.getByText(/(does|will) not (store|log)|never (takes|stores|logs)/i)).toHaveCount(0);
  const limits = page.getByRole("region", { name: "What it can and cannot do" });
  for (const text of [
    "Prove that a charge is wrong, or that an unmarked bill is right",
    "Take your own bill",
    "Give medical or legal advice",
    "Contact the hospital or your insurance, or promise that you get money back",
  ]) {
    await expect(limits).toContainText(text);
  }
  // Chat, letters and tracking appear once, as not available.
  const everything = (await page.locator(".home").textContent())!;
  expect(everything.match(/chat|letter|tracking|keeping track/gi)).toEqual(["letter", "chat", "letter", "keeping track"]);
  expect(everything).toContain("keeping track of a dispute are planned and not available");
  await expect(page.getByRole("contentinfo")).toContainText(
    "The sample bills, the hospital, the insurance plan, the prices and the billing codes here are fictional. This is not medical or legal advice.",
  );
});

test("the seven questions show and hide their answers", async ({ page }) => {
  await page.goto(WEB_URL);
  const questions = page.locator("#questions details");
  await expect(questions.locator("summary")).toHaveText([
    "Can I check my own bill here?",
    "I have a real bill in front of me. What can I do?",
    "Does a mark mean the hospital made a mistake?",
    "If nothing is marked, is the bill right?",
    "Where does the reference price come from?",
    "Does it use AI?",
    "Will it write a letter or contact the hospital?",
  ]);
  for (const question of await questions.all()) {
    const text = question.locator(".answer");
    await expect(text).toBeHidden();
    await question.locator("summary").click();
    await expect(text).toBeVisible();
    await question.locator("summary").click();
    await expect(text).toBeHidden();
  }
});

test("the only links to other sites go to three CMS.gov guides", async ({ page }) => {
  await page.goto(WEB_URL);
  const links = await page.locator("a[href^='http']").evaluateAll((links) =>
    links.map((link) => ({
      href: link.getAttribute("href"),
      text: link.textContent,
      target: link.getAttribute("target"),
    })),
  );
  expect(new Set(links.map(({ href }) => href))).toEqual(
    new Set(["check-your-bill-errors", "how-read-your-bill", "read-explanation-benefits"].map((page) => CMS + page)),
  );
  for (const { text, target } of links) {
    expect(text).toContain("CMS.gov");
    expect(text).toContain("(opens a new tab)");
    expect(target).toBe("_blank");
  }
});

test("everything can be used with the keyboard alone", async ({ page, openCase }) => {
  void openCase; // deletes the case
  await page.setViewportSize(PHONE);
  await page.goto(WEB_URL);
  await expect(sampleButton(page)).toBeVisible();
  const tabTo = async (target: ReturnType<Page["locator"]>) => {
    await page.keyboard.press("Tab");
    await expect(target).toBeFocused();
  };

  await tabTo(page.getByRole("link", { name: "Skip to the content" }));
  await tabTo(page.getByRole("banner").getByRole("link", { name: "medbill-audit" }));
  await tabTo(page.getByRole("button", { name: "Menu" }));
  await page.keyboard.press("Enter");
  for (const name of ["How it works", "What we check", "Privacy", "Questions"]) {
    await tabTo(page.getByRole("banner").getByRole("link", { name }));
  }
  await tabTo(page.getByRole("button", { name: /^Try the sample/ }));
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: "Menu" })).toBeFocused();

  await tabTo(sampleButton(page));
  await playThrough(page, async (index) => {
    await tabTo(lines(page).nth(index));
    await expect(lines(page).nth(index)).toBeInViewport({ ratio: 1 });
    await page.keyboard.press(index % 2 ? "Space" : "Enter");
  });

  // The quote's source comes first.
  await tabTo(page.getByRole("link", { name: /^Centers for Medicare/ }));
  await tabTo(page.getByRole("radio", { name: "You open the sample" }));
  for (const name of ["The app reads the line", "It runs four checks", "You get a note"]) {
    await page.keyboard.press("ArrowDown");
    await expect(page.getByRole("radio", { name })).toBeChecked();
  }
  await tabTo(page.getByRole("link", { name: /Patient Balance/ }));
  await tabTo(page.getByRole("radio", { name: "Hospital bill" }));
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("radio", { name: "Insurance statement" })).toBeChecked();
  for (const question of await page.locator("#questions details").all()) {
    await tabTo(question.locator("summary"));
    await page.keyboard.press("Enter");
    await expect(question.locator(".answer")).toBeVisible();
    if (await question.getByRole("link").count()) await tabTo(question.getByRole("link"));
  }

  await page.getByRole("link", { name: "Skip to the content" }).focus();
  await page.keyboard.press("Enter");
  await expect(page.getByRole("main")).toBeFocused();
  await tabTo(sampleButton(page));
  await page.keyboard.press("Enter");
  await page.waitForURL(/\/cases\//);
});

test.describe("without JavaScript", () => {
  test.use({ javaScriptEnabled: false });

  for (const size of [PHONE, DESKTOP]) {
    test(`the page can be read and used at ${size.width} px`, async ({ page }) => {
      await page.setViewportSize(size);
      await page.goto(WEB_URL);
      await expect(page.getByRole("heading", { name: "Four possible errors on one bill" })).toBeVisible();
      expect(
        await game(page)
          .locator("tbody tr")
          .evaluateAll((rows) =>
            rows.map((row) => {
              const badge = row.querySelector(".badge")!;
              const isFilled = getComputedStyle(row.querySelector("td.d")!).backgroundImage.includes("255, 243, 196");
              return isFilled && getComputedStyle(badge).visibility === "visible" ? Number(badge.textContent) : 0;
            }),
          ),
      ).toEqual(PLACES.map(({ mark }) => mark));
      const reasons = game(page).getByRole("listitem");
      await expect(reasons).toHaveCount(4);
      for (const [index, mark] of [1, 2, 3, 4].entries()) {
        await expect(reasons.nth(index)).toContainText(PLACES.find((place) => place.mark === mark)!.text);
      }
      for (const heading of [
        "The line as the hospital printed it",
        "The same line, taken apart",
        "Four questions",
        "What you read next to the bill",
      ]) {
        await expect(page.locator("#how h3", { hasText: heading })).toHaveCount(1);
      }
      // Each step and paper is one press away, by the style sheet alone.
      for (const name of ["The app reads the line", "It runs four checks", "You get a note", "You open the sample"]) {
        await page.locator("#how label", { hasText: name }).click();
        await expect(page.locator("#how h3:visible")).toHaveCount(1);
      }
      await page.locator("#checks label", { hasText: "Insurance statement" }).click();
      await expect(page.getByText("Total you owe")).toBeVisible();
      const question = page.locator("#questions details").first();
      await question.locator("summary").click();
      await expect(question.locator(".answer")).toBeVisible();

      await expect(page.getByText("The sample needs JavaScript to open.")).toHaveCount(2);
      for (const sentence of await page.getByText("The sample needs JavaScript to open.").all()) {
        await expect(sentence).toBeVisible();
      }
      await expect(openButtons(page)).toHaveCount(0);
      for (const name of ["Menu", "Show all four"]) await expect(page.getByRole("button", { name })).toHaveCount(0);
      await expect(page.getByText("1 of 4 found")).toBeHidden();
      await expect(page.getByText("Loading the sample bill…")).toBeHidden();
      await page.getByRole("banner").getByRole("link", { name: "Privacy" }).click();
      await expect(page.getByRole("heading", { name: "What happens with your data" })).toBeInViewport();
    });
  }
});

for (const size of [PHONE, DESKTOP]) {
  test(`the accessibility rules pass at ${size.width} px, also with the menu open and all marked`, async ({ page }) => {
    await page.setViewportSize(size);
    await page.goto(WEB_URL);
    await expect(sampleButton(page)).toBeVisible();
    // The highlighter stroke would be measured halfway.
    await page.emulateMedia({ reducedMotion: "reduce" });
    await expectAccessible(page);
    await page.getByRole("button", { name: "Show all four" }).click();
    for (const summary of await page.locator("#questions summary").all()) await summary.click();
    if (size === PHONE) await page.getByRole("button", { name: "Menu" }).click();
    await expectAccessible(page);
  });
}

/** What runs past the window or is cut off inside its box. */
const overflow = (page: Page) =>
  page.evaluate(() => ({
    page: document.documentElement.scrollWidth,
    cutOff: Array.from(document.querySelectorAll<HTMLElement>(".home *:not(.sr-only, .sr-only *, .skip, thead, thead *)"))
      .filter((element) => element.checkVisibility({ visibilityProperty: true }))
      .filter(
        (element) =>
          element.getBoundingClientRect().right > innerWidth + 0.5 ||
          (element.clientWidth > 0 && element.scrollWidth > element.clientWidth + 1),
      )
      .map((element) => element.outerHTML.slice(0, 80)),
    broken: Array.from(document.querySelectorAll(".home .nb, .home .num, .home .bill .a, .home .bill .x"))
      .filter((element) => element.checkVisibility({ visibilityProperty: true }))
      .filter((element) => {
        const range = document.createRange();
        range.selectNodeContents(element);
        return new Set(Array.from(range.getClientRects(), (box) => Math.round(box.top))).size > 1;
      })
      .map((element) => element.textContent),
  }));

for (const [name, size, fontSize] of [
  ["at 320 px", { width: 320, height: 700 }, 16],
  ["at 200% zoom in a 1280 px window", { width: 640, height: 360 }, 16],
  ["at 320 px with doubled text", { width: 320, height: 700 }, 32],
] as const) {
  test(`nothing is cut off ${name}`, async ({ page }) => {
    const browser = await page.context().newCDPSession(page);
    await browser.send("Page.enable");
    await browser.send("Page.setFontSizes", { fontSizes: { standard: fontSize } });
    await page.setViewportSize(size);
    await page.goto(WEB_URL);
    await expect(sampleButton(page)).toBeVisible();
    expect(await page.evaluate(() => getComputedStyle(document.documentElement).fontSize)).toBe(`${fontSize}px`);
    const fits = { page: size.width, cutOff: [], broken: [] };
    expect(await overflow(page)).toEqual(fits);

    await page.getByRole("button", { name: "Show all four" }).click();
    for (const summary of await page.locator("#questions summary").all()) await summary.click();
    for (const step of await page.locator("#how label").all()) {
      await step.click();
      expect(await overflow(page)).toEqual(fits);
    }
    await page.locator("#checks label", { hasText: "Insurance statement" }).click();
    for (const index of PLACES.keys()) {
      await lines(page).nth(index).click();
      expect(await overflow(page)).toEqual(fits);
    }
    await page.getByRole("button", { name: "Menu" }).click();
    expect(await overflow(page)).toEqual(fits);
  });
}

test("nothing moves when the device asks for reduced motion", async ({ page }) => {
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.goto(WEB_URL);
  await expect(sampleButton(page)).toBeVisible();
  const moving = () =>
    page.evaluate(() => ({
      animations: document.getAnimations().length,
      transitions: Array.from(document.querySelectorAll("*")).filter(
        (element) => !/^0s(, 0s)*$/.test(getComputedStyle(element).transitionDuration),
      ).length,
      scroll: getComputedStyle(document.documentElement).scrollBehavior,
    }));
  const still = { animations: 0, transitions: 0, scroll: "auto" };
  expect(await moving()).toEqual(still);
  await page.getByRole("button", { name: "Show all four" }).click();
  expect(await moving()).toEqual(still);
});

test("the home page asks nothing of other sites", async ({ page }) => {
  const origins = new Set<string>();
  page.on("request", (request) => origins.add(new URL(request.url()).origin));
  await page.setViewportSize(PHONE);
  await page.goto(WEB_URL);
  await expect(sampleButton(page)).toBeVisible();
  await page.getByRole("button", { name: "Show all four" }).click();
  await lines(page).first().click();
  for (const label of await page.locator("#how label, #checks label").all()) await label.click();
  for (const summary of await page.locator("#questions summary").all()) await summary.click();
  await page.getByRole("button", { name: "Menu" }).click();
  await page.getByRole("banner").getByRole("link", { name: "Privacy" }).click();
  await page.waitForLoadState("networkidle");
  // The shared page fixture fails the test on any content security policy error.
  expect([...origins].filter((origin) => origin !== WEB_URL && origin !== API_URL)).toEqual([]);
  await expect(page.getByRole("heading", { level: 1, name: HEADLINE })).toBeAttached();
});

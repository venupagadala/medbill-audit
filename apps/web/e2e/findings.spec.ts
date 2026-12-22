import { allChecksCompleted, audit, findings } from "./sample-results";
import { documentPage, expect, expectAccessible, note, PHONE, READY, test } from "./support";

const DUPLICATE = "The same chest image is listed twice";
const MISMATCH = "The bill asks for more than your insurance says you owe";

test("a visitor opens a sample, sees the possible errors and keeps them after a reload", async ({
  page,
  openCase,
  saveResults,
}) => {
  const caseId = await openCase();
  await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();

  await saveResults(caseId, READY);
  await expect(page.getByRole("heading", { name: "4 possible errors to ask about" })).toBeVisible();

  await page.reload();
  await expect(page.getByRole("heading", { name: "4 possible errors to ask about" })).toBeVisible();
  await expect(page.getByText("This is not medical or legal advice")).toBeVisible();
  await expect(documentPage(page, "Hospital bill")).toContainText("Chest image, two views");
  await expect(documentPage(page, "Insurance statement")).toContainText("Total you owe");
});

test("each finding says what, why, how much and how sure", async ({ page, openCase, saveResults }) => {
  await saveResults(await openCase(), READY);

  const duplicate = note(page, DUPLICATE);
  await expect(duplicate).toContainText("Possible duplicate charge");
  await expect(duplicate).toContainText("Both lines have the same code, date, time and price.");
  await expect(duplicate).toContainText("In question$140.00");
  await expect(duplicate).toContainText("How sure we areHigh. The documents show this clearly.");
  await expect(duplicate).toContainText("Hospital bill, DEMO-301, Oct 14, 2026 at 19:05");

  const price = note(page, "The first hour of IV fluid costs more than expected");
  await expect(price).toContainText("Possible high price");
  await expect(price).toContainText("In questionAmount not known");
  await expect(price).toContainText("How sure we areLow.");
  await expect(page.getByText("These are possible errors, not proven ones.")).toBeVisible();
});

test("the page lists the checks that ran and why others could not", async ({
  page,
  openCase,
  saveResults,
}) => {
  await saveResults(await openCase(), {
    ...READY,
    audit: {
      findings: [],
      checks: [
        ...allChecksCompleted.filter(({ check }) => check === "duplicate_charge"),
        { check: "code_conflict", status: "partial", reason: "One line has no code." },
        { check: "eob_mismatch", status: "not_run", reason: "There is no insurance statement." },
        { check: "high_price", status: "not_run", reason: "There are no reference prices." },
      ],
    },
  });

  await expect(
    page.getByRole("heading", { name: "The checks that ran found nothing to question" }),
  ).toBeVisible();
  await expect(page.getByText("This does not mean the bill is right.")).toBeVisible();
  await expect(page.getByText(/no errors/i)).toHaveCount(0);

  const checks = page.getByRole("region", { name: "What was checked" });
  await expect(checks).toContainText("The same charge listed twiceChecked");
  await expect(checks).toContainText("Partly checkedOne line has no code.");
  await expect(checks).toContainText("Not checkedThere is no insurance statement.");
  await expect(checks).toContainText("Not checkedThere are no reference prices.");
  await expectAccessible(page);
});

test("a bill that no check could look at is not reported as clean", async ({
  page,
  openCase,
  saveResults,
}) => {
  await saveResults(await openCase(), {
    ...READY,
    audit: {
      findings: [],
      checks: allChecksCompleted.map(({ check }) => ({ check, status: "not_run", reason: "No codes." })),
    },
  });
  await expect(page.getByRole("heading", { name: "None of the checks could run" })).toBeVisible();
});

test("the keyboard moves from a finding to its evidence and back", async ({
  page,
  openCase,
  saveResults,
}) => {
  await saveResults(await openCase(), READY);
  const insurance = documentPage(page, "Insurance statement");
  const mark = insurance.getByRole("button", { name: `Note 4. Possible error: ${MISMATCH}` });
  await expect(mark).not.toBeInViewport();

  const title = page.getByRole("button", { name: MISMATCH, exact: true });
  await title.focus();
  await page.keyboard.press("Enter");
  await expect(title).toHaveAttribute("aria-current", "true");
  await expect(title).toBeFocused();
  const billMark = documentPage(page, "Hospital bill").getByRole("button", { name: /^Note 4/ });
  await expect(billMark).toHaveAttribute("aria-current", "true");
  await expect(billMark).toBeInViewport();
  await expect(page.getByRole("status").filter({ hasText: "Note 4 chosen" })).toHaveText(
    "Note 4 chosen. Places marked on the documents: 2.",
  );

  await page.keyboard.press("Tab");
  await page.keyboard.press("Tab");
  await page.keyboard.press("Enter");
  await expect(mark).toBeFocused();
  await expect(mark).toBeInViewport();

  await page.keyboard.press("Enter");
  await expect(title).toBeFocused();
  await expect(title).toBeInViewport();
});

test("choosing a highlight selects its finding", async ({ page, openCase, saveResults }) => {
  await saveResults(await openCase(), READY);
  const title = page.getByRole("button", { name: DUPLICATE, exact: true });
  await expect(title).not.toHaveAttribute("aria-current");

  const marks = documentPage(page, "Hospital bill").getByRole("button", { name: /^Note 1/ });
  await expect(marks).toHaveCount(2);
  await marks.nth(1).click();
  await expect(title).toHaveAttribute("aria-current", "true");
  await expect(title).toBeFocused();
  // Both lines belong to the finding, so both change, and not only in color.
  for (const mark of await marks.all()) {
    await expect(mark).toHaveAttribute("aria-current", "true");
    await expect(mark).toHaveCSS("outline-style", "solid");
  }
});

test("two findings about one line both stay reachable", async ({ page, openCase, saveResults }) => {
  const [first, second] = findings;
  await saveResults(await openCase(), {
    ...READY,
    audit: { ...audit, findings: [first, { ...second, evidence: first.evidence }] },
  });
  const pageOfBill = documentPage(page, "Hospital bill");
  for (const number of ["1", "2"]) {
    const mark = pageOfBill.getByRole("button", { name: new RegExp(`^Note ${number}`) }).first();
    await mark.getByText(number, { exact: true }).click();
    await expect(
      page.getByRole("status").filter({ hasText: `Note ${number} chosen` }),
    ).toBeAttached();
  }
});

test("on a phone the document stays in view beside the chosen finding", async ({
  page,
  openCase,
  saveResults,
}) => {
  await page.setViewportSize(PHONE);
  await saveResults(await openCase(), READY);
  await page.getByRole("button", { name: MISMATCH, exact: true }).click();
  await expect(documentPage(page, "Hospital bill").getByRole("button", { name: /^Note 4/ })).toBeInViewport();
  await expect(page.getByRole("button", { name: MISMATCH, exact: true })).toBeInViewport();

  await note(page, MISMATCH).getByRole("button", { name: /^Total you owe/ }).click();
  await expect(documentPage(page, "Insurance statement").getByRole("button", { name: /^Note 4/ })).toBeInViewport();

  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - innerWidth);
  expect(overflow).toBeLessThanOrEqual(0);

  // Going back to a note must not leave it hidden under the documents.
  await page.getByRole("button", { name: "Bill", exact: true }).click();
  const firstMark = documentPage(page, "Hospital bill").getByRole("button", { name: /^Note 1/ }).first();
  await expect(firstMark).toBeInViewport({ ratio: 1 });
  const title = page.getByRole("button", { name: DUPLICATE, exact: true });
  await title.evaluate((element) => scrollBy(0, element.getBoundingClientRect().top - 100));
  await firstMark.click();
  await expect(title).toBeFocused();
  const documents = (await page.getByRole("region", { name: "Documents" }).boundingBox())!;
  await expect
    .poll(async () => (await title.boundingBox())!.y)
    .toBeGreaterThanOrEqual(documents.y + documents.height);
});

for (const [width, height] of [
  [667, 375],
  [740, 360],
  [720, 395],
  [320, 256],
]) {
  test(`choosing a finding shows its place in a ${width} by ${height} window`, async ({
    page,
    openCase,
    saveResults,
  }) => {
    await page.setViewportSize({ width, height });
    await saveResults(await openCase(), READY);
    await expect(documentPage(page, "Hospital bill")).toBeAttached();
    for (const [title, number] of [
      [DUPLICATE, 1],
      [MISMATCH, 4],
    ] as const) {
      await page.getByRole("button", { name: title, exact: true }).click();
      const mark = documentPage(page, "Hospital bill")
        .getByRole("button", { name: new RegExp(`^Note ${number}`) })
        .first();
      await expect(mark).toBeInViewport({ ratio: 0.9 });
    }
  });

  test(`choosing a finding while the page scrolls shows its place in a ${width} by ${height} window`, async ({
    page,
    openCase,
    saveResults,
  }) => {
    await page.setViewportSize({ width, height });
    await saveResults(await openCase(), READY);
    const mark = documentPage(page, "Hospital bill").getByRole("button", { name: /^Note 4/ }).first();
    await expect(mark).toBeAttached();
    const title = page.getByRole("button", { name: MISMATCH, exact: true });
    await title.scrollIntoViewIfNeeded();
    const start = await page.evaluate(() => scrollY);
    await page.keyboard.press("PageDown");
    await page.waitForFunction((start) => scrollY > start, start);
    await title.dispatchEvent("click");
    // What is left of the scroll could still move the page away.
    await page.evaluate(
      () =>
        new Promise<void>((resolve) => {
          let last = scrollY;
          let still = 0;
          const look = () => {
            still = scrollY === last ? still + 1 : 0;
            last = scrollY;
            if (still < 30) requestAnimationFrame(look);
            else resolve();
          };
          look();
        }),
    );
    await expect(mark).toBeInViewport({ ratio: 0.9 });
  });
}

test("long text without spaces does not widen the page", async ({ page, openCase, saveResults }) => {
  const long = "x".repeat(100);
  await page.setViewportSize(PHONE);
  await saveResults(await openCase(), {
    ...READY,
    audit: {
      checks: [{ check: "high_price", status: "not_run", reason: long }],
      findings: [{ ...findings[0], title: long, explanation: long }],
    },
  });
  await expect(page.getByRole("heading", { name: long })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBe(PHONE.width);
});

test("the result has no accessibility problems on a desktop or a phone", async ({
  page,
  openCase,
  saveResults,
}) => {
  await saveResults(await openCase(), READY);
  await expect(documentPage(page, "Insurance statement")).toBeVisible();
  await page.getByRole("button", { name: DUPLICATE, exact: true }).click();
  await expectAccessible(page);
  await page.setViewportSize(PHONE);
  await expectAccessible(page);
});

test("text from the API is shown as text, never as HTML", async ({ page, openCase, saveResults }) => {
  const hostile = '<img src="x" onerror="document.title=1"> <b>bold</b>';
  await saveResults(await openCase(), {
    ...READY,
    audit: {
      checks: [{ check: "high_price", status: "not_run", reason: hostile }],
      findings: [{ ...findings[0], title: hostile, explanation: hostile }],
    },
  });
  await expect(page.getByRole("heading", { name: hostile })).toBeVisible();
  await expect(page.getByText(hostile, { exact: true })).toHaveCount(3);
  await expect(page.locator("main img, main b")).toHaveCount(0);
});

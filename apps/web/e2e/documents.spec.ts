import type { Locator } from "@playwright/test";
import { WEB_URL } from "../playwright.config";
import { buildPdf } from "./pdf";
import { audit, bill, eob, findings } from "./sample-results";
import { documentPage, expect, expectFocusKept, expectFocusOnContent, PHONE, READY, test } from "./support";

const PAGE_WIDTH = 612; // US Letter in PDF points
const FIRST_LINE = findings[0].evidence[0].box;

/** Where a mark is on the page, in PDF points, and how the drawn text lies in it. */
function measure(mark: Locator) {
  return mark.evaluate((element, pageWidth) => {
    const canvas = element.parentElement!.querySelector("canvas")!;
    const [page, box] = [canvas.getBoundingClientRect(), element.getBoundingClientRect()];
    const points = pageWidth / page.width;
    const y0 = (box.top - page.top) * points;
    const y1 = (box.bottom - page.top) * points;

    // Reads the picture itself, so a page drawn at the wrong size or place fails.
    const pixels = canvas.width / pageWidth;
    const hasText = (from: number, to: number) =>
      canvas
        .getContext("2d")!
        .getImageData(0, Math.round(from * pixels), canvas.width, Math.max(1, Math.round((to - from) * pixels)))
        .data.some((value, index) => index % 4 === 0 && value < 128);
    return {
      box: { x0: (box.left - page.left) * points, y0, x1: (box.right - page.left) * points, y1 },
      isSharp: canvas.width >= page.width * devicePixelRatio - 1,
      textInside: hasText(y0 + 3, y1 - 3),
      textOnEdges: hasText(y0 - 1, y0 + 0.5) || hasText(y1 - 0.5, y1 + 1),
    };
  }, PAGE_WIDTH);
}

for (const [name, screen] of [
  ["desktop", { viewport: { width: 1440, height: 900 }, deviceScaleFactor: 1 }],
  ["phone", { viewport: PHONE, deviceScaleFactor: 3 }],
] as const) {
  test.describe(`on a ${name}`, () => {
    test.use(screen);

    test("marks lie on their lines at every page size", async ({ page, openCase, saveResults }) => {
      await saveResults(await openCase(), READY);
      const places = [
        { mark: documentPage(page, "Hospital bill").getByRole("button", { name: /^Note 1/ }).first(), box: FIRST_LINE },
        { mark: documentPage(page, "Hospital bill").getByRole("button", { name: /^Note 4/ }), box: bill.totals.patientDueEvidence!.box },
        { mark: documentPage(page, "Insurance statement").getByRole("button", { name: /^Note 4/ }), box: eob.patientOwesEvidence!.box },
      ];
      for (const size of ["100%", "150%", "200%", "300%"]) {
        if (size !== "100%") await page.getByRole("button", { name: "Larger" }).click();
        await expect(page.getByText(size, { exact: true })).toBeVisible();
        for (const { mark, box } of places) {
          await expect
            .poll(async () => {
              const { isSharp, textInside, textOnEdges } = await measure(mark);
              return { isSharp, textInside, textOnEdges };
            })
            .toEqual({ isSharp: true, textInside: true, textOnEdges: false });
          const measured = await measure(mark);
          for (const side of ["x0", "y0", "x1", "y1"] as const) {
            expect(Math.abs(measured.box[side] - box[side]), `${size} ${side}`).toBeLessThan(0.5);
          }
        }
      }
    });
  });
}

test("marks stay on their lines when the window changes size", async ({ page, openCase, saveResults }) => {
  await saveResults(await openCase(), READY);
  const mark = documentPage(page, "Hospital bill").getByRole("button", { name: /^Note 1/ }).first();
  await expect(mark).toBeVisible();
  await page.setViewportSize(PHONE);
  await expect.poll(async () => (await measure(mark)).textOnEdges).toBe(false);
  const { box, textInside } = await measure(mark);
  expect(textInside).toBe(true);
  expect(Math.abs(box.y0 - FIRST_LINE.y0)).toBeLessThan(0.5);
});

test("enlarged pages bring a chosen place into view", async ({ page, openCase, saveResults }) => {
  await page.setViewportSize(PHONE);
  await saveResults(await openCase(), READY);
  await expect(documentPage(page, "Hospital bill")).toBeVisible();
  for (let i = 0; i < 3; i++) await page.getByRole("button", { name: "Larger" }).click();
  await page.getByRole("button", { name: /^Total you owe/ }).click();
  await expect(
    documentPage(page, "Insurance statement").getByRole("button", { name: /^Note 4/ }),
  ).toBeInViewport();
});

for (const reducedMotion of ["reduce", "no-preference"] as const) {
  test(`scrolling to evidence respects the motion setting: ${reducedMotion}`, async ({
    page,
    openCase,
    saveResults,
  }) => {
    await page.emulateMedia({ reducedMotion });
    await saveResults(await openCase(), READY);
    await expect(documentPage(page, "Insurance statement")).toBeVisible();
    const pages = page.getByRole("region", { name: "Document pages" });
    const steps = pages.evaluate(
      (element) =>
        new Promise<number>((resolve) => {
          let count = 0;
          element.addEventListener("scroll", () => count++);
          element.addEventListener("scrollend", () => resolve(count));
        }),
    );
    await page.getByRole("button", { name: /^Total you owe/ }).click();
    if (reducedMotion === "reduce") expect(await steps).toBe(1);
    else expect(await steps).toBeGreaterThan(1);
  });
}

test("a document that fails to load can be tried again without losing the findings", async ({
  page,
  openCase,
  saveResults,
}) => {
  const address = "**/documents/bill";
  await page.route(address, (route) => route.abort());
  await saveResults(await openCase(), READY);
  await expect(page.getByText("The hospital bill could not be loaded.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "4 possible errors" })).toBeVisible();
  await page.unroute(address);
  await page.getByRole("button", { name: "Try again" }).click();
  await expectFocusKept(page);
  await expect(documentPage(page, "Hospital bill")).toContainText("Medical supplies");
  await expectFocusKept(page);
});

test("loading a document again after the session ended says that it ended", async ({
  page,
  openCase,
  saveResults,
  database,
}) => {
  const address = "**/documents/bill";
  await page.route(address, (route) => route.abort());
  const caseId = await openCase();
  await saveResults(caseId, READY);
  await expect(page.getByText("The hospital bill could not be loaded.")).toBeVisible();
  // The page must have stopped asking, so that only the document can notice.
  await expect(page.getByRole("heading", { name: "4 possible errors" })).toBeVisible();
  await database.query(
    "UPDATE app.sessions SET expires_at = now() WHERE id = (SELECT session_id FROM app.cases WHERE id = $1)",
    [caseId],
  );
  await page.unroute(address);
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByRole("heading", { name: "Your private session has ended" })).toBeVisible();
  await expectFocusOnContent(page);
});

test("marks and text belong to their own page, also when it is turned", async ({
  page,
  openCase,
  saveResults,
}) => {
  // The samples have one upright page, so the document is made here.
  const rotations = [0, 90, 180, 270] as const;
  await page.route("**/documents/bill", (route) =>
    route.fulfill({
      contentType: "application/pdf",
      headers: { "Access-Control-Allow-Origin": WEB_URL },
      body: buildPdf(rotations.map((rotate) => ({ text: `Turned ${rotate}`, rotate }))),
    }),
  );
  await saveResults(await openCase(), {
    ...READY,
    audit: {
      ...audit,
      findings: [{ ...findings[0], evidence: [{ document: "bill", page: 2, box: FIRST_LINE }] }],
    },
  });
  const sheet = (number: number) =>
    page.getByRole("group", { name: `Hospital bill, page ${number} of 4` });
  await expect(sheet(2).getByRole("button", { name: /^Note 1/ })).toBeAttached();
  await expect(page.getByRole("button", { name: /^Note 1/ })).toHaveCount(1);

  for (const [index, rotate] of rotations.entries()) {
    const text = sheet(index + 1).getByText(`Turned ${rotate}`);
    // The distance between the middle of the print and the middle of the text.
    await expect.poll(() => text.evaluate(distanceFromPrint), `turned ${rotate}`).toBeLessThan(4);
  }
});

/** In CSS pixels. Reads the picture of the page to find the print. */
function distanceFromPrint(text: Element): number {
  const canvas = text.closest(".sheet")!.querySelector("canvas");
  if (!canvas) return Infinity;
  const { data } = canvas.getContext("2d")!.getImageData(0, 0, canvas.width, canvas.height);
  const [xs, ys]: [number[], number[]] = [[], []];
  for (let i = 0; i < data.length; i += 4) {
    if (data[i] >= 128) continue;
    xs.push((i / 4) % canvas.width);
    ys.push(Math.floor(i / 4 / canvas.width));
  }
  const middle = (values: number[]) =>
    (values.reduce((a, b) => Math.min(a, b)) + values.reduce((a, b) => Math.max(a, b))) / 2;
  const page = canvas.getBoundingClientRect();
  const box = text.getBoundingClientRect();
  const scale = page.width / canvas.width;
  return Math.hypot(
    page.left + middle(xs) * scale - (box.left + box.width / 2),
    page.top + middle(ys) * scale - (box.top + box.height / 2),
  );
}

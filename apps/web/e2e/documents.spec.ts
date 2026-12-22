import type { Locator } from "@playwright/test";
import { bill, eob, findings } from "./sample-results";
import { documentPage, expect, PHONE, READY, test } from "./support";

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
  await expect(documentPage(page, "Hospital bill")).toContainText("Medical supplies");
});

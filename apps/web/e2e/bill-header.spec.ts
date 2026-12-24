import type { Page } from "@playwright/test";
import { WEB_URL } from "../playwright.config";
import { audit } from "./sample-results";
import {
  documentPage,
  expect,
  expectAccessible,
  PHONE,
  READY,
  sampleButton,
  test,
} from "./support";

const DESKTOP = { width: 1440, height: 900 };

const brand = (page: Page) => page.getByRole("banner").getByRole("link", { name: "medbill-audit" });

/** Where the mark is, once the header is there. */
async function markBox(page: Page) {
  await expect(brand(page)).toBeVisible();
  return brand(page).locator("svg").boundingBox();
}

async function expectHomeHeader(page: Page, onHome: Awaited<ReturnType<typeof markBox>>) {
  expect(await markBox(page)).toEqual(onHome);
  await brand(page).click();
  await expect(sampleButton(page)).toBeVisible();
}

for (const size of [PHONE, DESKTOP]) {
  test(`an opened bill and an unknown address have the home page's mark at ${size.width} px`, async ({
    page,
    openCase,
  }) => {
    await page.setViewportSize(size);
    await page.goto(WEB_URL);
    const onHome = await markBox(page);

    await openCase();
    await expect(page.getByRole("heading", { name: "Waiting to be read" })).toBeVisible();
    await expectHomeHeader(page, onHome);

    await page.goto(`${WEB_URL}/nothing-here`);
    await expectHomeHeader(page, onHome);
  });
}

test.describe("when a page cannot be shown", () => {
  // The browser reports the error that the page explains to the visitor.
  test.use({ breaksPolicy: true });

  test("an error page has the home page's mark", async ({ page, openCase }) => {
    await page.goto(WEB_URL);
    const onHome = await markBox(page);
    const caseId = await openCase();
    await page.route(`**/v1/cases/${caseId}`, (route) =>
      route.fulfill({ headers: { "Access-Control-Allow-Origin": WEB_URL }, json: { documents: {} } }),
    );
    await page.reload();
    await expect(page.getByRole("heading", { name: "The service did not answer" })).toBeVisible();
    await expectHomeHeader(page, onHome);
  });
});

test("the header of an opened bill has the notice and only the link home", async ({
  page,
  openCase,
}) => {
  await openCase();
  const header = page.getByRole("banner");
  await expect(header).toContainText(
    "The sample bills and billing codes here are fictional. This is not medical or legal advice.",
  );
  await expect(header.getByRole("link")).toHaveText(["medbill-audit"]);
  await expect(header.getByRole("button")).toHaveCount(0);
});

for (const size of [PHONE, DESKTOP]) {
  test(`every chosen note's place on the bill is in view and uncovered at ${size.width} px`, async ({
    page,
    openCase,
    saveResults,
  }) => {
    await page.setViewportSize(size);
    await saveResults(await openCase(), READY);
    const bill = documentPage(page, "Hospital bill");

    for (const [index, { title }] of audit.findings.entries()) {
      const mark = bill.getByRole("button", { name: new RegExp(`^Note ${index + 1}\\.`) }).first();
      const expectInView = async () => {
        // The whole mark is in the window and not scrolled out of the documents panel.
        await expect(mark).toBeInViewport({ ratio: 1 });
        await expect
          .poll(() =>
            mark.evaluate((element) => {
              const box = element.getBoundingClientRect();
              const top = document.elementFromPoint(box.x + box.width / 2, box.y + box.height / 2);
              return element.contains(top);
            }),
          )
          .toBe(true);
      };
      await page.getByRole("button", { name: title, exact: true }).click();
      await expect(mark).toHaveAttribute("aria-current", "true");
      await expectInView();
      // With the header in view.
      await page.evaluate(() => scrollTo({ top: 0, behavior: "instant" }));
      await expectInView();
    }
  });
}

// 1152 px is the narrowest window with everything in one row.
for (const width of [320, 1152, 1440]) {
  test(`the header has room for two more links at ${width} px`, async ({ page, openCase }) => {
    await page.setViewportSize({ width, height: 900 });
    await openCase();
    const header = page.getByRole("banner");
    await expect(brand(page)).toBeVisible();
    await header.evaluate((element) => {
      const nav = document.createElement("nav");
      for (const name of ["Your bills", "End session"]) {
        const link = nav.appendChild(document.createElement("a"));
        link.href = "/";
        link.textContent = name;
      }
      element.firstElementChild!.append(nav);
    });

    const parts = [brand(page), header.getByRole("paragraph")];
    for (const name of ["Your bills", "End session"]) {
      const link = header.getByRole("link", { name });
      expect((await link.boundingBox())!.height).toBeGreaterThanOrEqual(44);
      parts.push(link);
    }
    const boxes = await Promise.all(parts.map(async (part) => (await part.boundingBox())!));
    for (const [index, a] of boxes.entries()) {
      expect(a.x).toBeGreaterThanOrEqual(0);
      expect(a.x + a.width).toBeLessThanOrEqual(width);
      for (const b of boxes.slice(index + 1)) {
        const apart =
          a.x + a.width <= b.x || b.x + b.width <= a.x || a.y + a.height <= b.y || b.y + b.height <= a.y;
        expect(apart, JSON.stringify([a, b])).toBe(true);
      }
    }
    for (const part of parts) {
      expect(await part.evaluate((element) => element.scrollWidth - element.clientWidth)).toBeLessThanOrEqual(0);
    }
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  });
}

for (const size of [PHONE, DESKTOP]) {
  test(`an opened bill passes the accessibility check at ${size.width} px`, async ({
    page,
    openCase,
    saveResults,
  }) => {
    await page.setViewportSize(size);
    await saveResults(await openCase(), READY);
    await expect(page.getByRole("heading", { name: "4 possible errors to ask about" })).toBeVisible();
    await expect(documentPage(page, "Hospital bill")).toContainText("Chest image");
    await expectAccessible(page);
  });
}

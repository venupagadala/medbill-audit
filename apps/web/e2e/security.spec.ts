import { WEB_URL } from "../playwright.config";
import { documentPage, expect, READY, test } from "./support";

const OTHER_SITE = "https://other-site.example";

test.describe("the content security policy", () => {
  test.use({ breaksPolicy: true });

  test("blocks scripts, connections and inline code from elsewhere", async ({ page, openCase }) => {
    // Would succeed without the policy, so the test does not pass by lack of network.
    await page.route(`${OTHER_SITE}/**`, (route) =>
      route.fulfill({
        contentType: "text/javascript",
        headers: { "Access-Control-Allow-Origin": "*" },
        body: "document.documentElement.dataset.attacked = 'yes'",
      }),
    );
    await openCase();
    const outcome = await page.evaluate(async (site) => {
      const blocked: string[] = [];
      const allBlocked = new Promise<void>((resolve) => {
        document.addEventListener("securitypolicyviolation", (event) => {
          if (blocked.push(event.effectiveDirective) === 3) resolve();
        });
      });
      const external = document.createElement("script");
      external.src = `${site}/attack.js`;
      const settled = new Promise((resolve) => {
        external.onload = external.onerror = resolve;
      });
      const inline = document.createElement("script");
      inline.textContent = "document.documentElement.dataset.attacked = 'yes'";
      document.body.append(external, inline);
      await settled;
      const reached = await fetch(`${site}/steal`).then(() => true, () => false);
      if (!reached) await allBlocked;
      return { blocked, reached, attacked: document.documentElement.dataset.attacked };
    }, OTHER_SITE);

    expect(outcome.reached).toBe(false);
    expect(outcome.attacked).toBeUndefined();
    expect(outcome.blocked.sort()).toEqual(["connect-src", "script-src-elem", "script-src-elem"]);
  });

  test("keeps the PDF worker from connecting anywhere", async ({ page, openCase }) => {
    await page.context().route(`${OTHER_SITE}/**`, (route) =>
      route.fulfill({ headers: { "Access-Control-Allow-Origin": "*" }, body: "reached" }),
    );
    await openCase();
    await expect(documentPage(page, "Hospital bill")).toContainText("Medical supplies");
    const worker = page.workers().find((worker) => worker.url().includes("pdf.worker"))!;
    const reached = await worker.evaluate(
      (address) => fetch(address).then(() => true, () => false),
      `${OTHER_SITE}/steal`,
    );
    expect(reached).toBe(false);
  });
});

test("every page has a strict policy with a new nonce", async ({ request }) => {
  const policies = [];
  for (const path of [
    "/",
    "/",
    "/cases/x",
    "/nothing-here",
    // Close to the addresses of static files, but answered with a page.
    "/favicon.icoX",
    "/faviconXico",
    "/favicon.ico/x",
    "/_next/staticX",
  ]) {
    const response = await request.get(`${WEB_URL}${path}`);
    const policy = response.headers()["content-security-policy"];
    expect(policy).toContain("default-src 'none'");
    expect(policy).toContain("frame-ancestors 'none'");
    expect(policy).not.toMatch(/unsafe|\*/);
    expect(response.headers()["referrer-policy"]).toBe("no-referrer");
    policies.push(policy);
  }
  expect(new Set(policies).size).toBe(policies.length);

  const unknownFile = await request.get(`${WEB_URL}/_next/static/unknown.js`);
  expect(unknownFile.headers()["content-security-policy"]).toBe("default-src 'none'");
  expect(unknownFile.headers()["x-content-type-options"]).toBe("nosniff");
});

test("the session token stays in this tab and out of addresses and the page", async ({
  page,
  openCase,
  saveResults,
}) => {
  // The shared page fixture also checks every address and console message.
  await saveResults(await openCase(), READY);
  await expect(documentPage(page, "Hospital bill")).toBeVisible();
  const stored = await page.evaluate(() => Object.values(sessionStorage));
  expect(stored).toHaveLength(1);
  expect(await page.content()).not.toContain(stored[0]);
  expect(await page.evaluate(() => localStorage.length + document.cookie.length)).toBe(0);
});

test("the PDF library loads only on the case page", async ({ page, openCase }) => {
  const workers: string[] = [];
  page.on("request", (request) => {
    if (request.url().includes("pdf.worker")) workers.push(new URL(request.url()).origin);
  });
  await page.goto(WEB_URL);
  await expect(page.getByRole("button", { name: /^Check this sample bill/ })).toBeVisible();
  expect(workers).toEqual([]);
  await openCase();
  await expect(documentPage(page, "Hospital bill")).toBeVisible();
  expect(new Set(workers)).toEqual(new Set([WEB_URL]));
});

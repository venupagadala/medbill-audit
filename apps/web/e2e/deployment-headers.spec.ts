import nextConfig from "../next.config";
import { WEB_URL } from "../playwright.config";
import { expect, test } from "./support";

const HSTS = "max-age=31536000; includeSubDomains";

test("pages, not-found pages and static files are HTTPS only and have a policy", async ({ request }) => {
  const html = await (await request.get(WEB_URL)).text();
  const [script] = /\/_next\/static\/[^"']+\.js/.exec(html)!;
  for (const path of ["/", "/nothing-here", script, "/favicon.ico", "/_next/static/unknown.js"]) {
    const headers = (await request.get(`${WEB_URL}${path}`)).headers();
    expect(headers["strict-transport-security"], path).toBe(HSTS);
    expect(headers["content-security-policy"], path).toContain("default-src 'none'");
    expect(headers["x-content-type-options"], path).toBe("nosniff");
  }
});

// The check after a deployment waits for this, so that it does not test the old version.
test("a build on the host says which commit it is", async () => {
  process.env.VERCEL_GIT_COMMIT_SHA = "0123abc";
  const rules = await nextConfig.headers!();
  delete process.env.VERCEL_GIT_COMMIT_SHA;
  expect(rules[0].headers).toContainEqual({ key: "X-Commit", value: "0123abc" });
});

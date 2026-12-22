import AxeBuilder from "@axe-core/playwright";
import { test as base, expect, type Page } from "@playwright/test";
import { Client } from "pg";
import type { components } from "../src/lib/api/schema";
import { CONTENT_ID, SAMPLE_AREA_ID } from "../src/lib/focus";
import { DATABASE_URL, WEB_URL } from "../playwright.config";
import { audit, bill, eob } from "./sample-results";

export { expect };

type Schemas = components["schemas"];
type CaseResults = {
  status: Schemas["CaseStatus"];
  failureReason?: string;
  bill?: Schemas["Bill"];
  eob?: Schemas["Eob"];
  unclearFields?: Schemas["UnclearField"][];
  audit?: Schemas["AuditResult"];
};

export const READY: CaseResults = { status: "ready", bill, eob, audit };

type Fixtures = {
  /** Set by a test that makes the page break its own security policy. */
  breaksPolicy: boolean;
  database: Client;
  /** Opens the sample the way a visitor does. Every case that the test opens is deleted after it. */
  openCase: () => Promise<string>;
  /** Stores what the AI service would, in the contract's format. */
  saveResults: (caseId: string, results: CaseResults) => Promise<void>;
};

export const test = base.extend<Fixtures>({
  breaksPolicy: [false, { option: true }],

  database: async ({}, provide) => {
    const client = new Client({ connectionString: DATABASE_URL });
    await client.connect();
    await provide(client);
    await client.end();
  },

  openCase: async ({ page, database }, provide) => {
    const opened: string[] = [];
    page.on("framenavigated", (frame) => {
      const [, caseId] = /\/cases\/([0-9a-f-]{36})$/.exec(frame.url()) ?? [];
      if (caseId) opened.push(caseId);
    });
    await provide(async () => {
      await page.goto(WEB_URL);
      await sampleButton(page).click();
      await page.waitForURL(/\/cases\//);
      return opened.at(-1)!;
    });
    await database.query(
      "DELETE FROM app.sessions WHERE id IN (SELECT session_id FROM app.cases WHERE id = ANY($1))",
      [opened],
    );
  },

  saveResults: async ({ database }, provide) => {
    await provide(async (caseId, results) => {
      for (const kind of ["bill", "eob"] as const) {
        const data = results[kind];
        if (!data) continue;
        const unclear = (results.unclearFields ?? []).filter(({ path }) => path.startsWith(`/${kind}/`));
        await database.query(
          `INSERT INTO app.extractions
            (case_id, kind, data, unclear_fields, pipeline_version, model_version, prompt_version)
            VALUES ($1, $2, $3, $4, 'test', 'test', 'test')`,
          [caseId, kind, JSON.stringify(data), JSON.stringify(unclear)],
        );
      }
      if (results.audit) {
        await database.query(
          "INSERT INTO app.audits (case_id, data, rules_version) VALUES ($1, $2, 'test')",
          [caseId, JSON.stringify(results.audit)],
        );
      }
      await database.query(
        "UPDATE app.cases SET status = $2, failure_reason = $3, updated_at = now() WHERE id = $1",
        [caseId, results.status, results.failureReason],
      );
    });
  },

  // Holds for every test: the policy blocks nothing of ours, and the token
  // appears only in the Authorization header.
  page: async ({ page, breaksPolicy }, provide) => {
    const tokens = new Set<string>();
    const seen: string[] = [];
    page.on("request", (request) => {
      seen.push(request.url());
      const token = request.headers()["authorization"]?.replace("Bearer ", "");
      if (token) tokens.add(token);
    });
    page.on("console", (message) => seen.push(message.text()));
    page.on("pageerror", (error) => seen.push(`Page error: ${error.message}`));

    await provide(page);

    if (!breaksPolicy) {
      expect(seen.filter((text) => /Page error|Content Security Policy/.test(text))).toEqual([]);
    }
    for (const token of tokens) {
      expect(seen.filter((text) => text.includes(token))).toEqual([]);
    }
  },
});

/** The button under the first paragraph, which is there once the list has arrived. */
export function sampleButton(page: Page) {
  return page.locator(`#${SAMPLE_AREA_ID}`).getByRole("button", { name: /^Check the sample bill/ });
}

/** Runs the automated accessibility rules in light and in dark mode. */
export async function expectAccessible(page: Page) {
  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    const { violations } = await new AxeBuilder({ page }).analyze();
    expect(
      violations.map(({ id, nodes }) => ({ id, targets: nodes.map((node) => node.target) })),
      colorScheme,
    ).toEqual([]);
  }
}

/** The text of a long wait appears after five real seconds. */
export async function expectWakingNotice(page: Page) {
  await expect(page.getByText("may be waking up")).toBeVisible({ timeout: 10_000 });
}

/** Where the focus goes when the control that had it makes way for a new page state. */
export async function expectFocusOnContent(page: Page) {
  await expect(page.locator(`#${CONTENT_ID}`)).toBeFocused();
}

/** Whether the focus is on a control or inside the content, not lost to the page. */
export async function expectFocusKept(page: Page) {
  await expect.poll(() => page.evaluate(() => document.activeElement?.tagName)).not.toBe("BODY");
}

export const PHONE = { width: 390, height: 844 };

/** The note about a finding, found by its title. */
export function note(page: Page, title: string | RegExp) {
  return page.getByRole("listitem").filter({ has: page.getByRole("heading", { name: title }) });
}

export function documentPage(page: Page, name: "Hospital bill" | "Insurance statement") {
  return page.getByRole("group", { name: `${name}, page 1 of 1` });
}

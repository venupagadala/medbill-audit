import type { Page } from "@playwright/test";
import { API_URL } from "../playwright.config";

export const DESKTOP = { width: 1440, height: 900 };
export const SAMPLE = "Emergency visit with chest image";
export const HEADLINE = "See what to question on a hospital bill";
export const SAMPLES_URL = `${API_URL}/v1/samples`;
export const CASES_URL = `${API_URL}/v1/cases`;
export const SESSIONS_URL = `${API_URL}/v1/sessions`;

export const game = (page: Page) => page.locator(".game");
/** The panel that explains the line last pressed. */
export const answer = (page: Page) => game(page).getByRole("status");
/** The places of the bill that can be pressed, from top to bottom. */
export const lines = (page: Page) =>
  page.getByRole("table", { name: "Lines of a fictional hospital bill" }).getByRole("button");
export const openButtons = (page: Page) =>
  page.getByRole("button", { name: /^(Check the sample bill|Try the sample|Opening the bill…)(:|$)/ });

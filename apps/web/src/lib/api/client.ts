import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

type Schemas = components["schemas"];
export type Sample = Schemas["Sample"];
export type CaseDetail = Schemas["CaseDetail"];
export type CaseEvent = Schemas["CaseEvent"];
export type CaseStatus = Schemas["CaseStatus"];
export type AuditResult = Schemas["AuditResult"];
export type CheckName = Schemas["CheckName"];
export type DocumentFile = Schemas["DocumentFile"];
export type DocumentKind = Schemas["DocumentKind"];
export type Evidence = Schemas["Evidence"];
export type Finding = Schemas["Finding"];
export type UnclearField = Schemas["UnclearField"];

/** A sleeping free service takes about a minute to answer its first request. */
export const REQUEST_TIMEOUT_MS = 90_000;

/** The API's address. Server only: pages pass it to the browser as a prop. */
export function apiUrl(): string {
  const url = process.env.API_URL;
  if (!url) throw new Error("API_URL is not set");
  return url;
}

export function apiClient(baseUrl: string, token?: string) {
  return createClient<paths>({
    baseUrl,
    cache: "no-store",
    headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  });
}

export async function listSamples(baseUrl: string, signal: AbortSignal): Promise<Sample[]> {
  const { data, response } = await apiClient(baseUrl).GET("/v1/samples", { signal });
  if (!Array.isArray(data?.samples)) {
    throw new Error("The API did not return the sample list", { cause: response.status });
  }
  return data.samples;
}

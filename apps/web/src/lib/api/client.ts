import createClient from "openapi-fetch";
import type { components, paths } from "./schema";

export type Sample = components["schemas"]["Sample"];

export async function listSamples(): Promise<Sample[]> {
  const baseUrl = process.env.API_URL;
  if (!baseUrl) throw new Error("API_URL is not set");

  const { data } = await createClient<paths>({ baseUrl }).GET("/v1/samples", {
    cache: "no-store",
  });
  if (!data) throw new Error("The API did not return the sample list");
  return data.samples;
}

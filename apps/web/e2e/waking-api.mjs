// Stands in for an API that is waking up, which cannot be produced locally: the
// first answer is late, and everything after it stays unanswered.
import { createServer } from "node:http";

const WAKING_MS = 9_000;
const samples = ["First sample", "Second sample"].map((title, index) => ({
  id: `sample-${index + 1}`,
  title,
  description: "Made up for a test.",
  hasEob: false,
}));

createServer((request, response) => {
  if (request.url !== "/v1/samples") return;
  setTimeout(() => {
    response.setHeader("Content-Type", "application/json");
    response.end(JSON.stringify({ samples }));
  }, WAKING_MS);
}).listen(Number(process.env.PORT));

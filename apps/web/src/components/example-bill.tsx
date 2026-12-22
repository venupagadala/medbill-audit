import type { CheckName, Finding } from "@/lib/api/client";
import { CHECKS, CONFIDENCE, money } from "@/lib/words";

type Kind = {
  check: CheckName;
  name: string;
  title: string;
  explanation: string;
  /** Missing when the amount cannot be known. */
  amountCents?: number;
  confidence: Finding["confidence"];
};

// In the order in which the checks run, so the numbers match the opened sample.
const KINDS: Kind[] = [
  {
    check: "duplicate_charge",
    name: "Duplicate charge",
    title: "The chest image is listed twice",
    explanation:
      "Both lines have the same code, date, time and price. One of them may be a mistake.",
    amountCents: 14000,
    confidence: "high",
  },
  {
    check: "eob_mismatch",
    name: "Insurance mismatch",
    title: "The bill asks for more than the insurance says is owed",
    explanation:
      "The bill asks the patient to pay $652.00. The insurance statement says $412.00.",
    amountCents: 24000,
    confidence: "high",
  },
  {
    check: "high_price",
    name: "High price",
    title: "The first hour of IV fluid has a high price",
    explanation:
      "It is charged at more than three times the reference price. That is not proof of an error, but the hospital can explain it.",
    confidence: "low",
  },
  {
    check: "code_conflict",
    name: "Code conflict",
    title: "The electrolyte test may already be included",
    explanation:
      "The metabolic blood panel includes this test, so the two are not normally charged together.",
    amountCents: 1400,
    confidence: "medium",
  },
];

// A copy of sample er-001. A browser test compares the two.
const SERVICE_DATE = "2026-10-14";
const LINES = [
  { time: "18:20", code: "DEMO-102", description: "Emergency visit, complex", units: 1, cents: 117000 },
  { time: "18:45", code: "DEMO-202", description: "Metabolic blood panel", units: 1, cents: 4800, mark: 4 },
  { time: "18:45", code: "DEMO-203", description: "Single electrolyte test", units: 1, cents: 1400, mark: 4 },
  { time: "18:45", code: "DEMO-201", description: "Blood count panel", units: 1, cents: 3600 },
  { time: "22:10", code: "DEMO-201", modifier: "M1", description: "Blood count panel", units: 1, cents: 3600 },
  { time: "19:05", code: "DEMO-301", description: "Chest image, two views", units: 1, cents: 14000, mark: 1 },
  { time: "19:05", code: "DEMO-301", description: "Chest image, two views", units: 1, cents: 14000, mark: 1 },
  { time: "19:30", code: "DEMO-401", description: "IV fluid, first hour", units: 1, cents: 126000, mark: 3 },
  { time: "20:30", code: "DEMO-402", description: "IV fluid, additional hour", units: 2, cents: 19500 },
  { code: "DEMO-901", description: "Medical supplies", units: 1, cents: 8500 },
];
const TOTALS = [
  { name: "Total charges", cents: 312400 },
  { name: "Adjustments", cents: 110400 },
  { name: "Insurance paid", cents: 136800 },
  { name: "Amount you owe", cents: 65200, mark: 2 },
];

/**
 * A marked bill and the four kinds of possible errors on it. The chosen kind is
 * the checked radio button; the style sheet does the rest, without any script.
 */
export function ExampleBill() {
  return (
    <section aria-labelledby="example" className="example bg-desk pt-7 pb-9 wide:pb-10">
      <div className="mx-auto grid max-w-[88rem] gap-4 px-5 wide:grid-cols-[minmax(0,1.45fr)_minmax(0,1fr)] wide:grid-rows-[auto_1fr] wide:gap-x-10 wide:px-8">
        <div>
          <h2 id="example" className="section-title">
            Four kinds of possible errors, on one bill
          </h2>
          <p className="mt-1 text-muted">
            A fictional example. Choose a kind to see its place on the bill.
          </p>
        </div>

        <div className="paper example-paper">
          <div className="mb-2.5 pl-[2.35rem] min-[24rem]:pl-10">
            <p className="text-[1.0625rem] font-bold">Itemized hospital bill</p>
            <p className="flex flex-wrap gap-x-5 text-[0.8125rem] text-[#53605c]">
              <span>Example Valley Hospital (fictional)</span>
              <span className="hidden lg:inline">Account: SAMPLE-0001</span>
              <span className="hidden lg:inline">Statement date: 2026-11-05</span>
            </p>
          </div>
          <table>
            <caption className="sr-only">Lines of a fictional hospital bill</caption>
            <thead>
              <tr>
                <td className="gutter" />
                <th scope="col" className="extra">Date</th>
                <th scope="col">Time</th>
                <th scope="col" className="extra">Code</th>
                <th scope="col" className="modifier">Mod</th>
                <th scope="col">Description</th>
                <th scope="col" className="extra amount">Units</th>
                <th scope="col" className="amount">Charge</th>
              </tr>
            </thead>
            <tbody>
              {LINES.map((line, index) => (
                <tr key={index} className={line.mark ? "marked" : undefined} data-kind={line.mark}>
                  <td className="gutter">{line.mark && <MarkNumber kind={line.mark} />}</td>
                  <td className="extra">{SERVICE_DATE}</td>
                  <td>{line.time}</td>
                  <td className="extra">{line.code}</td>
                  <td className="modifier">{line.modifier}</td>
                  <td>{line.description}</td>
                  <td className="extra amount">{line.units}</td>
                  <td className="amount">{money(line.cents)}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <dl className="totals">
            {TOTALS.map(({ name, cents, mark }) => (
              <div key={name} className={mark ? "total marked" : "total"} data-kind={mark}>
                <dt>
                  {mark && <MarkNumber kind={mark} />} {name}
                </dt>
                <dd className="amount">{money(cents)}</dd>
              </div>
            ))}
          </dl>
        </div>

        <div>
          <div role="radiogroup" aria-labelledby="example" className="kinds">
            {KINDS.map(({ check, name }, index) => (
              <label key={check} className="kind">
                <input
                  type="radio"
                  name="kind"
                  id={`kind-${index + 1}`}
                  className="sr-only"
                  defaultChecked={index === 0}
                  aria-labelledby={`kind-name-${index + 1}`}
                  aria-describedby={`kind-note-${index + 1}`}
                />
                <span className="badge" aria-hidden="true">
                  {index + 1}
                </span>
                <span>
                  <span id={`kind-name-${index + 1}`} className="kind-name">
                    {name}
                  </span>
                  <span className="kind-check">{CHECKS[check].name}</span>
                </span>
              </label>
            ))}
          </div>
          {KINDS.map(({ check, title, explanation, amountCents, confidence }, index) => (
            <div key={check} className="kind-note" data-kind={index + 1}>
              <span className="badge" aria-hidden="true">
                {index + 1}
              </span>
              <div id={`kind-note-${index + 1}`}>
                <h3 className="text-lg leading-snug font-semibold">{title}</h3>
                <p className="mt-1.5">{explanation}</p>
                <dl>
                  <dt>In question</dt>
                  <dd className="font-semibold tabular-nums">
                    {amountCents === undefined ? "Amount not known" : money(amountCents)}
                  </dd>
                  <dt>How sure we are</dt>
                  <dd>{CONFIDENCE[confidence]}</dd>
                </dl>
              </div>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}

/** The number on a marked line. Pressing anywhere on that line chooses its kind. */
function MarkNumber({ kind }: { kind: number }) {
  return (
    <label htmlFor={`kind-${kind}`} className="mark-label">
      <span className="badge">{kind}</span>
      <span className="sr-only">, marked:</span>
    </label>
  );
}

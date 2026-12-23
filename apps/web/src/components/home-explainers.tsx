import { BILL_LINES, BILL_TOTALS, EOB_TOTALS, HIGH_PRICE_NOTE, HIGH_PRICE_TIMES, NOTES, REFERENCE_CENTS } from "@/lib/example";
import { CHECKS, CONFIDENCE, money } from "@/lib/words";
import { CmsLink } from "./cms-link";
import { whole } from "./whole";

const HARD = [
  ["Every line has a code and a short description you may not know.", "Says in plain words why a line may be wrong."],
  ["A repeat or an overlap is easy to miss in a long list.", "Compares every line with the others and points to the exact place."],
  ["The hospital and the insurance each send their own paper.", "Names both amounts when they differ."],
];

export function WhyHard() {
  return (
    <section className="section why" aria-labelledby="why-title">
      <div className="wrap">
        <div>
          <h2 className="title" id="why-title">
            A bill is hard to check on your own
          </h2>
          <blockquote>
            “Bills can be complex and confusing, but it’s important to review your bill for accuracy.”
          </blockquote>
          <p className="source muted">
            <CmsLink page="check-your-bill-errors">Centers for Medicare & Medicaid Services, CMS.gov</CmsLink>
          </p>
        </div>
        <table className="pairs">
          <thead>
            <tr>
              <th scope="col">What makes it hard</th>
              <th scope="col">What the app does</th>
            </tr>
          </thead>
          <tbody>
            {HARD.map(([problem, answer]) => (
              <tr key={problem}>
                <td>{problem}</td>
                <td>{answer}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </section>
  );
}

const [, panel, electrolyte, firstCount, secondCount, chest, secondChest, iv] = BILL_LINES;
const ivReference = REFERENCE_CENTS.ivFirstHour;

const STEPS = [
  ["You open the sample", "The bill and its insurance statement appear. No account."],
  ["The app reads the line", "Code picks out each value and remembers where it is printed."],
  ["It runs four checks", "Each check asks one question about the bill."],
  ["You get a note", "It gives the reason, the amount in question and how sure the app is. You decide what to ask."],
];

const FIELDS = [
  ["Date", "2026-10-14"],
  ["Time", iv.time],
  ["Code", iv.code],
  ["Description", iv.description],
  ["Units", "1"],
  ["Charge", money(iv.cents)],
  ["Place", "Bill, page 1"],
];

const QUESTIONS = [
  { question: "Is it listed twice?", answer: "No", reason: "No other line has this code." },
  { question: "Does the insurance agree?", answer: "See mark 2", reason: "This check compares the totals you owe, not this line." },
  {
    question: "Is the price far above the reference?",
    answer: "Yes",
    reason: `${money(iv.cents)} is ${iv.cents / ivReference} times ${money(ivReference)}. The limit is ${HIGH_PRICE_TIMES} times.`,
    isHit: true,
  },
  { question: "Does another code already include it?", answer: "No", reason: "No rule links this code with another on the bill." },
];

export function HowItWorks() {
  return (
    <section className="section band" id="how" tabIndex={-1} aria-labelledby="how-title">
      <div className="wrap">
        <h2 className="title" id="how-title">
          How it works: follow one line
        </h2>
        <p className="lead steps-lead">
          Choose a step to see how the app gets from the IV fluid charge to a note about it. The sample
          was read and checked in advance.
        </p>
        <div className="follow">
          <fieldset className="steps">
            <legend className="sr-only">Steps</legend>
            {STEPS.map(([name, text], index) => (
              <label key={name} className="choice">
                <input
                  type="radio"
                  name="step"
                  id={`step-${index + 1}`}
                  defaultChecked={index === 0}
                  aria-labelledby={`step-name-${index + 1}`}
                  aria-describedby={`step-text-${index + 1} step-picture-${index + 1}`}
                />
                <span className="n" aria-hidden="true">
                  {index + 1}
                </span>
                <b id={`step-name-${index + 1}`}>{name}</b>
                <small id={`step-text-${index + 1}`}>{text}</small>
              </label>
            ))}
          </fieldset>
          <div>
            <div className="paper stage" data-step="1" id="step-picture-1">
              <h3>The line as the hospital printed it</h3>
              <div aria-hidden="true">
                <div className="faint w92" />
                <div className="faint w84" />
              </div>
              <p className="printed">
                {[iv.time, iv.code, iv.description, money(iv.cents)].map((value) => (
                  <span key={value}>{whole(value!)}</span>
                ))}
              </p>
              <div aria-hidden="true">
                <div className="faint w88" />
                <div className="faint w70" />
              </div>
            </div>
            <div className="paper stage" data-step="2" id="step-picture-2">
              <h3>The same line, taken apart</h3>
              <dl className="fields">
                {FIELDS.map(([name, value]) => (
                  <div key={name}>
                    <dt>{name}</dt>
                    <dd>{whole(value!)}</dd>
                  </div>
                ))}
              </dl>
            </div>
            <div className="paper stage" data-step="3" id="step-picture-3">
              <h3>Four questions</h3>
              <ul className="tests">
                {QUESTIONS.map(({ question, answer, reason, isHit }) => (
                  <li key={question} className={isHit ? "hit" : undefined}>
                    <b>{question}</b> {answer}
                    <span>{whole(reason)}</span>
                  </li>
                ))}
              </ul>
            </div>
            <div className="paper stage" data-step="4" id="step-picture-4">
              <h3>What you read next to the bill</h3>
              <div className="mini-note">
                <span className="badge">3</span>
                <div>
                  <b>{CHECKS.high_price.finding}</b>
                  <p>{whole(HIGH_PRICE_NOTE)}</p>
                  <dl>
                    <dt>In question</dt>
                    <dd>Amount not known</dd>
                    <dt>How sure we are</dt>
                    <dd>{CONFIDENCE.low}</dd>
                  </dl>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>
    </section>
  );
}

function Check({
  mark,
  name,
  marked,
  but,
  source,
  children,
}: {
  mark: number;
  name: string;
  marked: string;
  but: string;
  source?: React.ReactNode;
  children: React.ReactNode;
}) {
  return (
    <article className="check">
      <div className="check-head">
        <span className="badge">{mark}</span>
        <h3>{name}</h3>
        <p>{marked}</p>
        <p className="muted">{but}</p>
        {source}
      </div>
      {children}
    </article>
  );
}

function Strip({ line, tone = "" }: { line: (typeof BILL_LINES)[number]; tone?: "hot" | "ok" | "" }) {
  return (
    <div className={`strip ${tone}`}>
      <span className="num">{line.time}</span>
      <span>{line.description}</span>
      <b className="num">{money(line.cents)}</b>
    </div>
  );
}

function Ledger({ id, className, rows }: { id: string; className: string; rows: [string, number, string?][] }) {
  return (
    <dl className={`ledger ${className}`} id={id}>
      {rows.map(([name, cents, tone]) => (
        <div key={name} className={tone}>
          <dt>{name}</dt>
          <dd>{whole(money(cents))}</dd>
        </div>
      ))}
    </dl>
  );
}

export function WhatWeCheck() {
  return (
    <section className="section" id="checks" tabIndex={-1} aria-labelledby="checks-title">
      <div className="wrap">
        <h2 className="title" id="checks-title">
          What we check
        </h2>
        <p className="lead muted checks-lead">
          Four kinds of possible errors, each shown on the sample bill, and why a marked charge can
          still be right.
        </p>

        <Check
          mark={1}
          name="Duplicate charge"
          marked="The same charge listed twice: same code, date, time and price."
          but="A repeat can be real. The blood count is listed at two different times, so the app does not mark it."
        >
          <figure className="paper evidence">
            <p className="group-label">Marked: nothing tells these two apart</p>
            <Strip line={chest} tone="hot" />
            <Strip line={secondChest} tone="hot" />
            <p className="group-label">Not marked: the times differ</p>
            <Strip line={firstCount} tone="ok" />
            <Strip line={secondCount} tone="ok" />
          </figure>
        </Check>

        <Check
          mark={2}
          name="Insurance mismatch"
          marked="The bill asks for more than the insurance statement says you owe."
          but="The app cannot tell which paper is right. The billing office or the health plan can."
          source={
            <p className="source">
              <CmsLink page="read-explanation-benefits">
                “Your bill should not be higher than the Patient Balance. If it is, talk to your
                provider.” CMS.gov
              </CmsLink>
            </p>
          }
        >
          <figure className="paper evidence two">
            <fieldset className="switch">
              <legend className="sr-only">Paper to show</legend>
              <label className="choice">
                <input type="radio" name="paper" id="paper-bill" aria-describedby="side-bill" defaultChecked />
                Hospital bill
              </label>
              <label className="choice">
                <input type="radio" name="paper" id="paper-eob" aria-describedby="side-eob" />
                Insurance statement
              </label>
            </fieldset>
            <Ledger
              id="side-bill"
              className="bill-side"
              rows={[
                ["Total charges", BILL_TOTALS.charges],
                ["Adjustments", BILL_TOTALS.adjustments],
                ["Insurance paid", BILL_TOTALS.insurancePaid, "part"],
                ["Amount you owe", BILL_TOTALS.patientDue, "hot"],
              ]}
            />
            <Ledger
              id="side-eob"
              className="eob-side"
              rows={[
                ["Billed by the hospital", EOB_TOTALS.billed],
                ["Not allowed by the plan", EOB_TOTALS.notAllowed],
                ["Plan paid", EOB_TOTALS.planPaid, "part"],
                ["Total you owe", EOB_TOTALS.patientOwes, "hot"],
              ]}
            />
            <figcaption>
              {whole(
                `Switch papers and watch the last two lines. Both differ by ${NOTES[1].amount}. The app marks the total. The statement’s first three amounts are its lines added up.`,
              )}
            </figcaption>
          </figure>
        </Check>

        <Check
          mark={3}
          name="High price"
          marked={`A price more than ${HIGH_PRICE_TIMES} times a reference price.`}
          but="A high price is not proof of an error, and the hospital can explain it. The reference prices here are fictional."
        >
          <figure className="paper evidence">
            <div className="price">
              <b>Charged: {whole(money(iv.cents))}</b>
              <div className="bar full" />
              <b>Reference: {whole(money(ivReference))}</b>
              <div className="bar sixth" />
              <span className="limit">Marked above {whole(money(ivReference * HIGH_PRICE_TIMES))}</span>
            </div>
            <figcaption>
              {whole(
                `IV fluid, first hour, is ${iv.cents / ivReference} times its reference price. Most other lines on this bill are about 1.5 times theirs.`,
              )}
            </figcaption>
          </figure>
        </Check>

        <Check
          mark={4}
          name="Code conflict"
          marked="Two billing codes that should not appear together, because one already includes the other."
          but="Some pairs are allowed when the bill marks them as separate, and then the app leaves them alone."
        >
          <figure className="paper evidence">
            <div className="nest">
              <Strip line={panel} />
              <p className="inner">Already includes the single electrolyte test</p>
            </div>
            <div className="plus">
              <span className="num">{electrolyte.time}</span>
              <span>Single electrolyte test, charged again</span>
              <b className="num">{money(electrolyte.cents)}</b>
            </div>
          </figure>
        </Check>
      </div>
    </section>
  );
}

import { CmsLink } from "./cms-link";
import { Brand } from "./home-header";
import { EndSample } from "./sample";
import { SectionLink } from "./section-link";

const FACTS = [
  ["No account and no upload", "You open a fictional bill. The app never asks for yours."],
  [
    "Deleted after 7 days",
    "What you open is deleted after 7 days. Until then, a closed tab may be reopened in this browser, so take care on a shared computer.",
  ],
  [
    "Patient details",
    "The app is built to leave out a patient’s name, address, birth date and member number. On an unusual bill it could miss one, which is one more reason why it does not take real bills yet.",
  ],
  [
    "Built with care, not ready for real bills",
    "The app is designed as if every bill were real. Real ones would still need legal and security reviews first.",
  ],
];

const TOLD = [
  ["Heading words from a fixed list", "“Amount”"],
  ["Kind of value", "Amounts of money"],
  ["Compared with other columns", "Never larger than column 4"],
];

export function Privacy() {
  return (
    <section className="section privacy deep" id="privacy" tabIndex={-1} aria-labelledby="privacy-title">
      <div className="wrap">
        <div>
          <h2 className="title" id="privacy-title">
            What happens with your data
          </h2>
          <dl className="facts">
            {FACTS.map(([term, text]) => (
              <div key={term}>
                <dt>{term}</dt>
                <dd>{text}</dd>
              </div>
            ))}
          </dl>
        </div>
        <div className="sent">
          <div className="paper">
            <h3>Stays in the app: every value on the bill</h3>
            <div className="colgrid" aria-hidden="true">
              <b>Date</b>
              <b>Code</b>
              <b>Item</b>
              <b>?</b>
              {Array.from({ length: 16 }, (_, index) => (
                <span key={index} className={index % 4 === 3 ? "q" : undefined} />
              ))}
            </div>
          </div>
          <div className="paper">
            <h3>Sent to an AI model: only if a column is unclear, and only a description of the table’s columns</h3>
            <ul className="told">
              {TOLD.map(([what, example]) => (
                <li key={what}>
                  <span>{what}</span>
                  <b>{example}</b>
                </li>
              ))}
            </ul>
          </div>
          <p className="source on-deep">An invented example. When every column is clear, nothing is sent.</p>
        </div>
      </div>
    </section>
  );
}

const CAN = [
  "Read an itemized emergency-room or hospital outpatient bill",
  "Look for four kinds of possible errors",
  "Point to the exact line and explain the reason",
  "Say how sure it is, and which checks could not run",
];

const CANNOT = [
  "Prove that a charge is wrong, or that an unmarked bill is right",
  "Take your own bill: only the sample can be opened",
  "Give medical or legal advice",
  "Contact the hospital or your insurance, or promise that you get money back",
];

export function Limits() {
  return (
    <section className="section" id="limits" tabIndex={-1} aria-labelledby="limits-title">
      <div className="wrap">
        <h2 className="title" id="limits-title">
          What it can and cannot do
        </h2>
        <div className="can">
          <Abilities title="It can" items={CAN} mark="M2 8.5l4 4 8-9" />
          <Abilities title="It cannot" items={CANNOT} mark="M3 3l10 10M13 3L3 13" />
        </div>
      </div>
    </section>
  );
}

function Abilities({ title, items, mark }: { title: string; items: string[]; mark: string }) {
  return (
    <div>
      <h3>{title}</h3>
      <ul>
        {items.map((item) => (
          <li key={item}>
            <svg viewBox="0 0 16 16" aria-hidden="true">
              <path d={mark} fill="none" stroke="currentColor" strokeWidth="2.2" />
            </svg>
            {item}
          </li>
        ))}
      </ul>
    </div>
  );
}

const QUESTIONS = [
  {
    question: "Can I check my own bill here?",
    answer: (
      <p>
        No. Only the sample bill can be opened, and there is no upload. A real bill holds health
        information, and this app has not had the legal and security reviews it would need to accept
        one.
      </p>
    ),
  },
  {
    question: "I have a real bill in front of me. What can I do?",
    answer: (
      <>
        <p>
          The US government’s Medicare agency (CMS) suggests asking the billing department for a
          detailed bill, making sure you were not billed twice for the same service, and comparing
          the bill with your explanation of benefits.
        </p>
        <p className="source">
          <CmsLink page="check-your-bill-errors">Check your medical bill for errors, CMS.gov</CmsLink>
        </p>
      </>
    ),
  },
  {
    question: "Does a mark mean the hospital made a mistake?",
    answer: (
      <p>
        No. A mark is a possible error: a place worth asking about. The charge can be right, and the
        billing office can explain it.
      </p>
    ),
  },
  {
    question: "If nothing is marked, is the bill right?",
    answer: (
      <p>
        No. The app looks for four kinds of possible errors only. It also tells you when a check
        could not run, and why.
      </p>
    ),
  },
  {
    question: "Where does the reference price come from?",
    answer: (
      <p>
        It is invented for this project, like the billing codes, because the real code sets are
        licensed. A marked price here says nothing about prices at a real hospital.
      </p>
    ),
  },
  {
    question: "Does it use AI?",
    answer: (
      <p>
        Ordinary code reads the values, does the math and runs the four checks. A hosted AI model may
        be asked one thing only: what an unclear table column holds. It gets no value from the bill.
      </p>
    ),
  },
  {
    question: "Will it write a letter or contact the hospital?",
    answer: (
      <p>
        No. The app contacts no one. Asking questions in a chat, a draft dispute letter and keeping
        track of a dispute are planned and not available.
      </p>
    ),
  },
];

export function Questions() {
  return (
    <section className="section band questions" id="questions" tabIndex={-1} aria-labelledby="questions-title">
      <div className="wrap">
        <h2 className="title" id="questions-title">
          Questions
        </h2>
        <div className="faq">
          {QUESTIONS.map(({ question, answer }) => (
            <details key={question}>
              <summary>{question}</summary>
              <div className="answer">{answer}</div>
            </details>
          ))}
        </div>
      </div>
    </section>
  );
}

export function LastCall() {
  return (
    <section className="last deep" aria-labelledby="last-title">
      <div className="wrap">
        <h2 className="title" id="last-title">
          See the whole bill with its notes
        </h2>
        <p className="lead">
          Open the sample emergency visit and its insurance statement, and read each note next to the
          line it is about.
        </p>
        <EndSample />
        <p className="nojs">The sample needs JavaScript to open.</p>
      </div>
    </section>
  );
}

const ON_THIS_PAGE = [
  ["how", "How it works"],
  ["checks", "What we check"],
  ["privacy", "Privacy"],
  ["limits", "What it cannot do"],
  ["questions", "Questions"],
];

export function Footer() {
  return (
    <footer className="foot">
      <div className="wrap cols">
        <div>
          <Brand />
          <p className="notice">
            The sample bills, the hospital, the insurance plan, the prices and the billing codes here
            are fictional. This is not medical or legal advice.
          </p>
        </div>
        <div>
          <h2>On this page</h2>
          <ul>
            {ON_THIS_PAGE.map(([id, name]) => (
              <li key={id}>
                <SectionLink id={id}>{name}</SectionLink>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <h2>If you have a real bill</h2>
          <ul>
            <li>
              <CmsLink page="check-your-bill-errors">Check your medical bill for errors, CMS.gov</CmsLink>
            </li>
            <li>
              <CmsLink page="how-read-your-bill">How to read your medical bill, CMS.gov</CmsLink>
            </li>
            <li>
              <CmsLink page="read-explanation-benefits">How to read an explanation of benefits, CMS.gov</CmsLink>
            </li>
          </ul>
        </div>
      </div>
    </footer>
  );
}

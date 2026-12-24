"use client";

import { useRef, useState } from "react";
import { flushSync } from "react-dom";
import { BILL_LINES, BILL_TOTALS, NOT_MARKED, NOTES } from "@/lib/example";
import { money } from "@/lib/words";
import { whole } from "./whole";

type Row = { id: string; description: string; cents: number; time?: string; code?: string; mark?: number };

const ROWS: Row[] = [
  ...BILL_LINES,
  { id: "due", description: "Amount you owe", cents: BILL_TOTALS.patientDue, mark: 2 },
];

const LAST = " That was the last of the four.";
const ALL = { title: "All four are marked", text: "Press a marked line to read why it may be wrong." };

type Game = {
  found: number[];
  /** The line last pressed, or "all" after all four were shown. */
  chosen: string;
  looked: string[];
  isLast: boolean;
  isUsed: boolean;
};

// The duplicate charge is marked and explained from the start.
const START: Game = { found: [1], chosen: "bill-6", looked: [], isLast: false, isUsed: false };

/**
 * Scrolls the smallest distance that shows the whole row between the header's message and the answer,
 * or the foot of the window where the answer does not stick to it. A row pressed with a pointer moves
 * only up, out from under a stuck answer.
 */
function keepRowInView(row: Element, isPointed = false) {
  const slip = row.closest(".game")!.querySelector<HTMLElement>(".answer-slip")!;
  const isStuck = getComputedStyle(slip).position === "sticky";
  if (isPointed && !isStuck) return;
  const { top, bottom } = row.getBoundingClientRect();
  const message = document.querySelector(".site .pop.on")?.closest("nav");
  const from = Math.max(0, message?.getBoundingClientRect().bottom ?? 0);
  // The answer's height, not its place: from far above, it is not yet stuck.
  const to = innerHeight - (isStuck ? slip.offsetHeight : 0);
  const by = !isPointed && top < from ? top - from : Math.max(0, Math.min(bottom - to, top - from));
  // At once: the browser's own scroll to the focus follows, and leaves a row that can be seen.
  if (by) scrollBy({ top: by, behavior: "instant" });
}

/** A bill to press: every line answers. Without JavaScript all four are marked and listed. */
export function BillGame() {
  const [{ found, chosen, looked, isLast, isUsed }, setGame] = useState(START);
  const answer = useRef<HTMLDivElement>(null);
  const chosenMark = ROWS.find((row) => row.id === chosen)?.mark;
  const note = NOTES.find(({ mark }) => mark === chosenMark);
  const isComplete = found.length === NOTES.length;

  function press({ id, mark }: Row) {
    setGame((game) => {
      const isNew = mark !== undefined && !game.found.includes(mark);
      const next = isNew ? [...game.found, mark] : game.found;
      return {
        found: next,
        chosen: id,
        looked: mark === undefined ? [...game.looked, id] : game.looked,
        isLast: isNew && next.length === NOTES.length,
        isUsed: true,
      };
    });
  }

  function showAll() {
    // The button goes away, so the answer takes the focus.
    answer.current?.focus({ preventScroll: true });
    setGame((game) => ({ ...game, found: NOTES.map(({ mark }) => mark), chosen: "all", isLast: false }));
  }

  return (
    <div className={isUsed ? "game used" : "game"} role="group" aria-labelledby="game-title">
      <div className="game-head">
        <div>
          <h2 className="sub" id="game-title">
            <span className="jsonly">One possible error is marked. Can you find the other three?</span>
            <span className="nojs">Four possible errors on one bill</span>
          </h2>
          <p>
            <span className="jsonly">Press any line on the bill to see what the app says about it.</span>
            <span className="nojs">Each number on the bill belongs to a reason below.</span>
          </p>
        </div>
        <p className="tally">
          <span>
            {found.length} of {NOTES.length} found
          </span>
          {NOTES.map(({ mark }) => (
            <i key={mark} aria-hidden="true" className={found.includes(mark) ? "on" : undefined}>
              {mark}
            </i>
          ))}
        </p>
      </div>

      <div className="paper bill-sheet">
        <div className="paper-head">
          <strong>Itemized hospital bill</strong>
          <span>Example Valley Hospital (fictional)</span>
        </div>
        <table className="bill">
          <caption className="sr-only">Lines of a fictional hospital bill</caption>
          <thead>
            <tr>
              <td className="g" />
              <th scope="col">Time</th>
              <th scope="col" className="x">
                Code
              </th>
              <th scope="col">Description</th>
              <th scope="col" className="a">
                Charge
              </th>
            </tr>
          </thead>
          <tbody>
            {ROWS.map((row) => {
              const { id, mark } = row;
              const isMarked = mark !== undefined && found.includes(mark);
              const isNow = chosenMark === undefined ? chosen === id : mark === chosenMark;
              const isLooked = looked.includes(id);
              const isClear = mark === undefined && (isLooked || isComplete);
              const classes = ["r", id === "due" && "due", isMarked && "marked", isNow && "now", isLooked && "looked"];
              return (
                <tr
                  key={id}
                  className={classes.filter(Boolean).join(" ")}
                  data-mark={mark}
                  onClick={(event) => {
                    const line = event.currentTarget;
                    // The first press makes the answer stick, so it is on the page before the row is placed.
                    flushSync(() => press(row));
                    // A press from the keyboard counts no clicks.
                    keepRowInView(line, event.detail > 0);
                  }}
                  onFocus={({ currentTarget, target }) => {
                    if (target.matches(":focus-visible")) keepRowInView(currentTarget);
                  }}
                >
                  <td className="g">
                    <span className="badge" aria-hidden="true">
                      {mark}
                    </span>
                  </td>
                  <td className="num t">{row.time}</td>
                  <td className="x">{row.code}</td>
                  <td className="d">
                    <button type="button" className="press">
                      {row.description}
                      <span className="sr-only jsonly">
                        {isMarked ? `, marked ${mark}` : isClear ? ", not marked" : ""}
                      </span>
                      {mark !== undefined && <span className="sr-only nojs">, marked {mark}</span>}
                    </button>
                  </td>
                  <td className="a">{money(row.cents)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      <div className={note || chosen === "all" ? "answer-slip hit" : "answer-slip"}>
        {/* Unseen copies of every answer keep room for the longest. */}
        {NOTES.map((each) => (
          <div key={each.mark} className="keeper" aria-hidden="true">
            <Answer {...each} text={each.text + LAST} />
          </div>
        ))}
        {Object.entries(NOT_MARKED).map(([id, each]) => (
          <div key={id} className="keeper" aria-hidden="true">
            <Answer {...each} />
          </div>
        ))}
        <div ref={answer} role="status" tabIndex={-1}>
          {chosen === "all" ? (
            <Answer {...ALL} />
          ) : note ? (
            <Answer {...note} text={isLast ? note.text + LAST : note.text} />
          ) : (
            <Answer {...NOT_MARKED[chosen]} />
          )}
        </div>
      </div>
      <div className="game-foot">
        <button type="button" className={isComplete ? "done" : undefined} onClick={showAll}>
          Show all four
        </button>
      </div>
      <ol className="nojs-notes nojs">
        {NOTES.map(({ mark, title, text }) => (
          <li key={mark}>
            <strong>
              {mark}. {title}.
            </strong>{" "}
            {whole(text)}
          </li>
        ))}
      </ol>
    </div>
  );
}

function Answer({ title, text, amount, sure }: { title: string; text: string; amount?: string; sure?: string }) {
  return (
    <>
      <h3>{title}</h3>
      <p>{whole(text)}</p>
      {amount && (
        <dl>
          <div>
            <dt>In question</dt>
            <dd>{whole(amount)}</dd>
          </div>
          <div>
            <dt>How sure we are</dt>
            <dd>{sure}</dd>
          </div>
        </dl>
      )}
    </>
  );
}

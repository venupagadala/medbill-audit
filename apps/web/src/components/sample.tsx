"use client";

import { useRouter } from "next/navigation";
import { createContext, use, useEffect, useRef, useState } from "react";
import { flushSync } from "react-dom";
import { listSamples, REQUEST_TIMEOUT_MS, type Sample } from "@/lib/api/client";
import { focusContent, SAMPLE_AREA_ID } from "@/lib/focus";
import { openSample, type OpenResult } from "@/lib/open-sample";
import { forgetToken } from "@/lib/session";
import { WAKING } from "@/lib/words";

/** The three places from which the sample can be opened. */
type Place = "sample" | "header" | "end";
type List = { samples: Sample[] } | { failure: keyof typeof LIST_FAILURES } | "loading";
type Problem = Extract<OpenResult, { problem: string }>["problem"] | "offline";

const WAKING_AFTER_MS = 5_000;
const LOADING_SAMPLE = "Loading the sample bill…";
const OPEN_LABEL = "Check the sample bill";
const FREE = "Free, with no account. You can open a fictional sample here, not your own bill.";
const OFFLINE = "You seem to be offline. Connect to the internet, then try again.";

const LIST_FAILURES = {
  offline: OFFLINE,
  unreachable:
    "The sample bill could not be loaded because the service did not answer. It may still be waking up. Wait a minute, then try again.",
};

const PROBLEMS: Record<Problem, string> = {
  offline: OFFLINE,
  case_limit_reached:
    "You have opened as many bills as one private session allows. Start a new session to continue. The bills you opened before will no longer be available.",
  too_many_requests: "You have opened many bills today. Please come back tomorrow.",
  visits_limited:
    "The bill could not be opened because the app is limiting new visits for now. Please try again later.",
  unreachable:
    "The bill could not be opened because the service did not answer. It may still be waking up. Wait a minute, then try again.",
};

async function fetchList(apiUrl: string): Promise<List> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), REQUEST_TIMEOUT_MS);
  try {
    return { samples: await listSamples(apiUrl, controller.signal) };
  } catch (error) {
    // The type or the status only: nothing about a visitor or an address.
    const { name, cause } = error as Error;
    console.error(`The sample list could not be loaded: ${typeof cause === "number" ? `status ${cause}` : name}`);
    return { failure: navigator.onLine ? "unreachable" : "offline" };
  } finally {
    clearTimeout(timer);
  }
}

function useIsLate(isWaiting: boolean) {
  const [isLate, setLate] = useState(false);
  useEffect(() => {
    if (!isWaiting) return;
    const timer = setTimeout(() => setLate(true), WAKING_AFTER_MS);
    return () => {
      clearTimeout(timer);
      setLate(false);
    };
  }, [isWaiting]);
  return isLate;
}

function useSampleState(apiUrl: string) {
  const router = useRouter();
  const [list, setList] = useState<List>("loading");
  // One for the page: two bills opened at once would overwrite each other's session.
  const [opening, setOpening] = useState<Place>();
  const [failed, setFailed] = useState<{ place: Place; problem: Problem }>();
  const isLate = useIsLate(list === "loading" || opening !== undefined);

  useEffect(() => {
    void fetchList(apiUrl).then(setList);
  }, [apiUrl]);

  // Gone once the visitor has left the page, by Back for example.
  const isOnPage = useRef(false);
  useEffect(() => {
    isOnPage.current = true;
    return () => {
      isOnPage.current = false;
    };
  }, []);

  const sample = typeof list === "object" && "samples" in list ? list.samples.at(0) : undefined;

  async function open(place: Place) {
    if (opening || !sample) return;
    // The messages in the page have their room below the button. The header's stay with it.
    if (place !== "header") {
      document.getElementById(areaId(place))?.scrollIntoView({ block: "nearest", behavior: "instant" });
    }
    setOpening(place);
    setFailed(undefined);
    const result = await openSample(apiUrl, sample.id);
    if (!isOnPage.current) return;
    if ("caseId" in result) {
      router.push(`/cases/${result.caseId}`);
      return; // stays busy until the case page replaces this one
    }
    const isOffline = result.problem === "unreachable" && !navigator.onLine;
    setFailed({ place, problem: isOffline ? "offline" : result.problem });
    setOpening(undefined);
  }

  return {
    list,
    sample,
    opening,
    failed,
    isLate,
    open,
    dismiss: () => setFailed(undefined),
    retry() {
      setList("loading");
      void fetchList(apiUrl).then(setList);
    },
  };
}

const SampleContext = createContext<ReturnType<typeof useSampleState> | undefined>(undefined);

export function SampleProvider({ apiUrl, children }: { apiUrl: string; children: React.ReactNode }) {
  return <SampleContext value={useSampleState(apiUrl)}>{children}</SampleContext>;
}

function useSample() {
  const state = use(SampleContext);
  if (!state) throw new Error("SampleProvider is missing");
  return state;
}

const areaId = (place: Place) => (place === "sample" ? SAMPLE_AREA_ID : `${SAMPLE_AREA_ID}-${place}`);

/** Where the list is shown as loading or failed, with the button to try again. */
function leadToSampleArea() {
  document.getElementById(SAMPLE_AREA_ID)?.scrollIntoView({ block: "center" });
  focusContent(SAMPLE_AREA_ID);
}

/** One of the three buttons. Without a sample it leads to the place that says why. */
function OpenButton({
  place,
  label,
  ref,
  onLead,
}: {
  place: Place;
  label: string;
  ref: React.Ref<HTMLButtonElement>;
  onLead?: () => void;
}) {
  const { sample, opening, open } = useSample();
  const shown = opening ? "Opening the bill…" : label;

  function press() {
    if (sample) return void open(place);
    onLead?.();
    leadToSampleArea();
  }

  // aria-disabled keeps the focus here while the bill opens.
  return (
    <button
      ref={ref}
      type="button"
      className="button main"
      aria-disabled={opening !== undefined}
      aria-label={sample && `${shown}: ${sample.title}`}
      onClick={press}
    >
      {shown}
    </button>
  );
}

/** What happened to a press, shown at the button that was pressed. */
function Messages({
  place,
  button,
  onClose,
  status,
  alert,
}: {
  place: Place;
  /** The button above the message. It takes the focus when a pressed message control goes away. */
  button: React.RefObject<HTMLButtonElement | null>;
  /** For a message that covers the page: closes it and places the focus. */
  onClose?: (dismiss: () => void) => void;
  /** What is shown when there is no news about a press. */
  status?: React.ReactNode;
  /** A failure that is not about a press. */
  alert?: string;
}) {
  const { opening, failed, isLate, open, dismiss } = useSample();
  const problem = failed?.place === place ? failed.problem : undefined;
  const isWaking = opening === place && isLate;
  const message = problem ? PROBLEMS[problem] : alert;

  function openInNewSession() {
    button.current?.focus({ preventScroll: true });
    forgetToken();
    void open(place);
  }

  return (
    <>
      {/* Both stay in the page, so that a screen reader hears what arrives. */}
      <div role="status">{isWaking ? <p>{WAKING}</p> : !message && status}</div>
      <div role="alert">{message && <p>{message}</p>}</div>
      <div className="row">
        {problem === "case_limit_reached" && (
          <button type="button" className="button quiet" onClick={openInNewSession}>
            Start a new session
          </button>
        )}
        {problem && onClose && (
          <button type="button" className="button quiet" onClick={() => onClose(dismiss)}>
            Close
          </button>
        )}
      </div>
    </>
  );
}

function ReadyText({ title, description }: { title: string; description?: string }) {
  return (
    <>
      <p>
        <strong>{title}.</strong> {description}
      </p>
      <p>{FREE}</p>
    </>
  );
}

/** Room for the longest thing that can stand under a button. */
function Keeper() {
  return (
    <div className="keeper" aria-hidden="true">
      <p>{PROBLEMS.case_limit_reached}</p>
      <span className="button">Start a new session</span>
    </div>
  );
}

/** The sample under the first paragraph, whatever its state. */
export function SampleArea() {
  const { list, sample, isLate, retry } = useSample();
  const button = useRef<HTMLButtonElement>(null);
  const failure = typeof list === "object" && "failure" in list ? list.failure : undefined;

  function tryAgain() {
    focusContent(SAMPLE_AREA_ID);
    retry();
  }

  let status: React.ReactNode;
  if (list === "loading") {
    status = <p>{isLate ? WAKING : FREE}</p>;
  } else if (sample) {
    status = <ReadyText {...sample} />;
  } else {
    status = <p>There is no sample bill to open right now. Please come back later.</p>;
  }

  return (
    <div className="sample" id={SAMPLE_AREA_ID} tabIndex={-1}>
      <div className="control">
        <span className="button keeper" aria-hidden="true">
          {OPEN_LABEL}
        </span>
        <div role="status">{list === "loading" && <p>{LOADING_SAMPLE}</p>}</div>
        {sample && <OpenButton ref={button} place="sample" label={OPEN_LABEL} />}
        {failure && (
          <button type="button" className="button main" onClick={tryAgain}>
            Try again
          </button>
        )}
      </div>
      <div className="slot">
        <Keeper />
        <div>
          <Messages place="sample" button={button} status={status} alert={failure && LIST_FAILURES[failure]} />
        </div>
      </div>
    </div>
  );
}

/** The button of the last section. */
export function EndSample() {
  const button = useRef<HTMLButtonElement>(null);
  return (
    <div className="sample end" id={areaId("end")}>
      <div className="control">
        <span className="button keeper" aria-hidden="true">
          {OPEN_LABEL}
        </span>
        <OpenButton ref={button} place="end" label={OPEN_LABEL} />
      </div>
      <div className="slot">
        <Keeper />
        <div>
          <Messages place="end" button={button} />
        </div>
      </div>
    </div>
  );
}

/** Whether part of an element is in the window with nothing over it. */
function isInSight(element: Element) {
  if (!element.checkVisibility()) return false;
  const { top, bottom, left, right } = element.getBoundingClientRect();
  const x = (Math.max(left, 0) + Math.min(right, innerWidth)) / 2;
  const y = (Math.max(top, 0) + Math.min(bottom, innerHeight)) / 2;
  return element.contains(document.elementFromPoint(x, y));
}

/** The section across the middle of the window, or one above it that can take the focus. Else the content. */
function sectionInSight() {
  let section = document.elementFromPoint(innerWidth / 2, innerHeight / 2)?.closest("main > *");
  while (section && !section.matches("[tabindex]")) section = section.previousElementSibling;
  return section && isInSight(section) ? (section as HTMLElement) : document.querySelector("main")!;
}

/** The header's button, with its message hanging from it. */
export function HeaderSample({
  onLead,
  menuButton,
  isMenuOpen,
}: {
  onLead: () => void;
  menuButton: React.RefObject<HTMLButtonElement | null>;
  isMenuOpen: boolean;
}) {
  const { opening, failed, isLate } = useSample();
  const button = useRef<HTMLButtonElement>(null);
  const message = useRef<HTMLDivElement>(null);
  // From the press on, so that the button stays in view when a phone's menu closes.
  const hasMessage = failed?.place === "header" || opening === "header";

  // Where the focus was before it came to the message, the section a link led to for example.
  const cameFrom = useRef<HTMLElement>(null);

  // "Close" never scrolls the page, and leaves the focus on something that can be seen.
  function close(dismiss: () => void) {
    const menu = menuButton.current!;
    // Without a Menu button, the header's button stays in view.
    if (!menu.checkVisibility()) {
      button.current!.focus({ preventScroll: true });
      return dismiss();
    }
    // Judged with the message gone: what it covered can be seen, and the header may have left the window.
    flushSync(dismiss);
    const top = scrollY;
    const places = [isMenuOpen ? button.current : null, cameFrom.current, menu];
    const target = places.find((place) => place && isInSight(place)) ?? sectionInSight();
    target.focus({ preventScroll: true });
    // A line of the bill that is partly under the answer brings itself into view.
    scrollTo({ top, behavior: "instant" });
  }

  // The phone's menu can be taller than the room it has. Only it is scrolled: the header stays at the
  // top, and scrolling the page to the message would move what the visitor is reading.
  useEffect(() => {
    const menu = message.current?.closest("nav");
    if (!hasMessage || !menu || !window.matchMedia("(max-width: 53.99rem)").matches) return;
    const { top, bottom } = message.current!.getBoundingClientRect();
    const room = menu.getBoundingClientRect();
    menu.scrollTop += Math.max(0, Math.min(bottom - room.bottom, top - room.top));
  }, [hasMessage, isLate, failed]);

  return (
    <>
      <OpenButton ref={button} place="header" label="Try the sample" onLead={onLead} />
      <div
        ref={message}
        className={hasMessage ? "pop on" : "pop"}
        onFocus={({ relatedTarget }) => {
          const from = relatedTarget as HTMLElement | null;
          // Moving within the message changes nothing. From the rest of the header, an older place is forgotten.
          if (!from?.closest(".pop")) cameFrom.current = from?.closest("header") ? null : from;
        }}
      >
        <Messages place="header" button={button} onClose={close} />
      </div>
    </>
  );
}

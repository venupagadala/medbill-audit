"use client";

import Link from "next/link";
import { useRef, useState } from "react";
import { HeaderSample } from "./sample";
import { SectionLink } from "./section-link";

const SECTIONS = [
  ["how", "How it works"],
  ["checks", "What we check"],
  ["privacy", "Privacy"],
  ["questions", "Questions"],
];

export function Brand() {
  return (
    <Link className="brand" href="/">
      <svg viewBox="0 0 26 31" aria-hidden="true">
        <path d="M1.5 1.5h16l7 7v21h-23z" fill="#fff" stroke="#18211f" strokeWidth="2" />
        <path d="M6 11h9M6 24h13" stroke="#18211f" strokeWidth="2" />
        <path d="M4 15h18v5H4z" fill="#ffdf57" />
        <path d="M6 17.5h13" stroke="#18211f" strokeWidth="2" />
      </svg>
      medbill-audit
    </Link>
  );
}

export function HomeHeader() {
  const [isOpen, setOpen] = useState(false);
  const menuButton = useRef<HTMLButtonElement>(null);
  const close = () => setOpen(false);

  function closeOnEscape(event: React.KeyboardEvent) {
    if (event.key !== "Escape" || !isOpen) return;
    close();
    menuButton.current?.focus();
  }

  return (
    <header className="site" onKeyDown={closeOnEscape}>
      <div className="wrap">
        <Brand />
        <button
          ref={menuButton}
          type="button"
          className="menu-button"
          aria-expanded={isOpen}
          aria-controls="nav"
          onClick={() => setOpen(!isOpen)}
        >
          Menu
        </button>
        <nav id="nav" aria-label="Main" className={isOpen ? "open" : undefined}>
          <ul>
            {SECTIONS.map(([id, name]) => (
              <li key={id}>
                <SectionLink id={id} onChoose={close}>
                  {name}
                </SectionLink>
              </li>
            ))}
            <li className="try">
              <HeaderSample onLead={close} menuButton={menuButton} isMenuOpen={isOpen} />
            </li>
          </ul>
        </nav>
      </div>
    </header>
  );
}

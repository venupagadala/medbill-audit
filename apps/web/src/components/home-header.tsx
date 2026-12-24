"use client";

import { useRef, useState } from "react";
import { Brand } from "./brand";
import { HeaderSample } from "./sample";
import { SectionLink } from "./section-link";

const SECTIONS = [
  ["how", "How it works"],
  ["checks", "What we check"],
  ["privacy", "Privacy"],
  ["questions", "Questions"],
];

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

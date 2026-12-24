"use client";

import { useEffect, useRef, useState } from "react";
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
  const more = useRef<HTMLDivElement>(null);

  // Shows that the phone's menu or message goes on below its edge.
  useEffect(() => {
    const strip = more.current!;
    const box = strip.parentElement!;
    const update = () => {
      strip.hidden = box.scrollHeight - box.scrollTop - box.clientHeight <= 1;
    };
    const sizes = new ResizeObserver(update);
    sizes.observe(box);
    sizes.observe(box.firstElementChild!);
    box.addEventListener("scroll", update);
    return () => {
      sizes.disconnect();
      box.removeEventListener("scroll", update);
    };
  }, []);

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
          <div ref={more} className="more" aria-hidden="true" hidden />
        </nav>
      </div>
    </header>
  );
}

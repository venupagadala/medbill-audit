import Link from "next/link";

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

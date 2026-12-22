/** A whole page that explains one situation and offers a way on. */
export function Message({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <main className="mx-auto max-w-[88rem] px-5 py-14 wide:px-8 wide:py-24">
      <title>{`${title} | medbill-audit`}</title>
      <h1 className="page-title">{title}</h1>
      <div className="mt-4 max-w-prose space-y-5">{children}</div>
    </main>
  );
}

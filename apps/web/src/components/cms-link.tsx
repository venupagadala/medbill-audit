const GUIDES = "https://www.cms.gov/initiatives/your-patient-rights/medical-bill-rights/get-help/guides-resources/";

/** The page's only links to another site: three CMS.gov guides. */
export function CmsLink({
  page,
  children,
}: {
  page: "check-your-bill-errors" | "how-read-your-bill" | "read-explanation-benefits";
  children: React.ReactNode;
}) {
  return (
    <a href={GUIDES + page} target="_blank" rel="noreferrer">
      {children}
      <span className="sr-only"> (opens a new tab)</span>
    </a>
  );
}

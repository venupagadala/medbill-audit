import type { Metadata } from "next";
import { CaseView } from "@/components/case-view";
import { apiUrl } from "@/lib/api/client";

export const metadata: Metadata = { title: "Your bill | medbill-audit" };

export default async function CasePage({ params }: PageProps<"/cases/[caseId]">) {
  const { caseId } = await params;
  return <CaseView key={caseId} apiUrl={apiUrl()} caseId={caseId} />;
}

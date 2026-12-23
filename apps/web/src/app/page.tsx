import { BillGame } from "@/components/bill-game";
import { HowItWorks, WhatWeCheck, WhyHard } from "@/components/home-explainers";
import { HomeHeader } from "@/components/home-header";
import { Footer, LastCall, Limits, Privacy, Questions } from "@/components/home-more";
import { SampleArea, SampleProvider } from "@/components/sample";
import { SectionLink } from "@/components/section-link";
import { apiUrl } from "@/lib/api/client";
import "./home.css";

// The browser asks for the sample list, so this page never waits for the API.
export default function Home() {
  return (
    <SampleProvider apiUrl={apiUrl()}>
      <div className="home">
        <title>medbill-audit: see what to question on a hospital bill</title>
        <SectionLink id="main" className="skip">
          Skip to the content
        </SectionLink>
        <HomeHeader />
        <main id="main" tabIndex={-1}>
          <section className="hero deep">
            <div className="wrap">
              <div className="intro">
                <h1 className="display">See what to question on a hospital bill</h1>
                <p className="lead">
                  medbill-audit looks for possible errors in an itemized hospital bill, shows you the
                  exact line and explains the reason in plain words. It is for patients and the
                  people helping them.
                </p>
                <SampleArea />
                <p className="nojs">
                  The sample needs JavaScript to open. The rest of this page works without it.
                </p>
              </div>
              <BillGame />
            </div>
          </section>
          <WhyHard />
          <HowItWorks />
          <WhatWeCheck />
          <Privacy />
          <Limits />
          <Questions />
          <LastCall />
        </main>
        <Footer />
      </div>
    </SampleProvider>
  );
}

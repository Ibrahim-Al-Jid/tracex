import { ArrowRight, Braces, FileCheck2, GitBranch, Layers3, LockKeyhole, ScanLine } from "lucide-react";
import { Link } from "react-router";
import { BrandMark } from "../components/BrandMark";
import "./landing.css";

const capabilities = [
  { icon: Braces, title: "Source analysis", description: "Check JavaScript, TypeScript and Python against supported framework rules." },
  { icon: Layers3, title: "Dependency checks", description: "Match pinned npm and PyPI package versions against reviewed advisories." },
  { icon: FileCheck2, title: "Evidence-backed findings", description: "See the affected file or package, the evidence behind it and what the review covered." },
];

export function HomePage() {
  return (
    <div className="landing">
      <a className="skip-link" href="#landing-main">Skip to content</a>
      <header className="landing-header landing-wrap">
        <a className="landing-logo" href="/" aria-label="TraceX home">
          <BrandMark size={30} />
          <span>Trace<span>X</span></span>
        </a>
        <nav aria-label="Main navigation" className="landing-nav">
          <a href="#how-it-works">How it works</a>
          <a href="#capabilities">Capabilities</a>
          <a href="#security">Security</a>
        </nav>
        <div className="landing-account">
          <Link className="landing-sign-in" to="/login">Sign in</Link>
          <Link className="landing-button landing-button--compact" to="/login?mode=register">Get started <ArrowRight aria-hidden="true" /></Link>
        </div>
      </header>

      <main id="landing-main" tabIndex={-1}>
        <section className="landing-hero" aria-labelledby="landing-title">
          <img className="landing-hero-art" src="/images/trace-reference.webp" width={561} height={332}
            alt="" fetchPriority="high" />
          <div className="landing-hero-content landing-wrap">
            <div className="landing-hero-copy">
              <h1 id="landing-title">Hunt the unseen.<br /><span>Secure your code.</span></h1>
              <p>Evidence-first security reviews for your source code and dependencies.</p>
              <div className="landing-actions">
                <Link className="landing-button" to="/login">Start a review <ArrowRight aria-hidden="true" /></Link>
                <a className="landing-button landing-button--outline" href="#how-it-works">Explore TraceX <ArrowRight aria-hidden="true" /></a>
              </div>
            </div>
          </div>
        </section>

        <section className="landing-capabilities landing-wrap" id="capabilities" aria-label="Capabilities">
          {capabilities.map(({ icon: Icon, title, description }) => (
            <article className="landing-capability" key={title}>
              <span className="landing-symbol"><Icon size={23} strokeWidth={1.65} aria-hidden="true" /></span>
              <div><h2>{title}</h2><p>{description}</p></div>
            </article>
          ))}
        </section>

        <div className="landing-details landing-wrap" id="how-it-works">
          <section className="landing-detail" aria-labelledby="inputs-h">
            <GitBranch className="landing-detail-icon" size={21} aria-hidden="true" />
            <h2 id="inputs-h">What you can review</h2>
            <p>Upload a ZIP up to 50 MiB, or import a specific commit through a read-only GitHub installation.</p>
            <p>Checks cover Express, Flask and Django configurations, selected CORS patterns in Fastify, NestJS and Koa, and pinned npm and PyPI dependencies.</p>
          </section>
          <section className="landing-detail" aria-labelledby="limits-h">
            <ScanLine className="landing-detail-icon" size={21} aria-hidden="true" />
            <h2 id="limits-h">Review coverage</h2>
            <p>TraceX reads a snapshot without running your code. Coverage shows which checks ran, which failed and where human review is still needed.</p>
          </section>
          <section className="landing-detail" id="security" aria-labelledby="privacy-h">
            <LockKeyhole className="landing-detail-icon" size={21} aria-hidden="true" />
            <h2 id="privacy-h">Your code stays yours</h2>
            <p>Projects are private. Code sharing is off by default and requires your opt-in and a model connection for the review.</p>
            <p>Evidence points to files and locations. Deleted projects have a 48-hour restore window.</p>
          </section>
        </div>

      </main>

      <footer className="landing-footer landing-wrap">
        <a className="landing-logo" href="/" aria-label="TraceX home"><BrandMark size={22} /><span>Trace<span>X</span></span></a>
        <a href="#security">Security &amp; privacy</a>
      </footer>
    </div>
  );
}

import { ArrowDownRight, ArrowRight, Braces, FileCheck2, GitBranch, Layers3, LockKeyhole, ScanLine } from "lucide-react";
import { Link } from "react-router";
import { BrandMark } from "../../../shared/ui/data-display/brand-mark";
import "../styles/landing.css";

const capabilities = [
  { icon: Braces, title: "Source analysis", description: "Check JavaScript, TypeScript and Python for supported security patterns.", href: "#source-rules" },
  { icon: Layers3, title: "Dependency checks", description: "Match pinned npm and PyPI package versions against security advisories.", href: "#dependencies" },
  { icon: FileCheck2, title: "Evidence-backed findings", description: "See where each finding came from and which checks ran.", href: "#limits-h" },
];

export function HomePage() {
  return (
    <div className="landing landing-home">
      <a className="skip-link" href="#landing-main">Skip to content</a>
      <div className="landing-home-header">
        <header className="landing-header landing-wrap">
          <a className="landing-logo" href="/" aria-label="TraceX home">
            <BrandMark size={46} />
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
      </div>

      <main id="landing-main" tabIndex={-1}>
        <section className="landing-hero" aria-labelledby="landing-title">
          <img
            className="landing-hero-art"
            src="/images/neon-earth-sprint.webp"
            srcSet="/images/neon-earth-sprint-800.webp 800w, /images/neon-earth-sprint.webp 1690w"
            sizes="100vw"
            alt=""
            width={1690}
            height={931}
            fetchPriority="high"
            decoding="async"
          />
          <div className="landing-hero-content landing-wrap">
            <div className="landing-hero-copy">
              <h1 id="landing-title">Find security risks.<br /><span>See the evidence.</span></h1>
              <p>Review your source code and dependencies. See what TraceX found, where it found it, and which checks it ran.</p>
              <div className="landing-actions">
                <Link className="landing-button" to="/login">Start a review <ArrowRight aria-hidden="true" /></Link>
                <a className="landing-button landing-button--outline" href="#how-it-works">Explore TraceX <ArrowRight aria-hidden="true" /></a>
              </div>
            </div>
          </div>
        </section>

        <div className="landing-details landing-wrap" id="how-it-works">
          <section className="landing-detail" aria-labelledby="inputs-h">
            <GitBranch className="landing-detail-icon" size={20} aria-hidden="true" />
            <h2 id="inputs-h">What you can review</h2>
            <p>Upload a ZIP up to 50 MiB, or import a specific commit through a read-only GitHub installation.</p>
            <p id="source-rules">Source checks cover Express, Flask and Django configurations and selected CORS patterns in Fastify, NestJS and Koa.</p>
            <p id="dependencies">Dependency checks use supported npm and PyPI files with pinned versions.</p>
          </section>
          <section className="landing-detail" aria-labelledby="limits-h">
            <ScanLine className="landing-detail-icon" size={20} aria-hidden="true" />
            <h2 id="limits-h">Review coverage</h2>
            <p>TraceX reads a snapshot without running your code. Each review shows the checks that ran, the checks that were skipped or failed, and the findings that still need a person to review them.</p>
          </section>
          <section className="landing-detail" id="security" aria-labelledby="privacy-h">
            <LockKeyhole className="landing-detail-icon" size={20} aria-hidden="true" />
            <h2 id="privacy-h">Your code stays yours</h2>
            <p>Projects are private. Code sharing is off by default and requires your opt-in and a model connection for the review.</p>
          </section>
        </div>
        <section className="landing-capabilities landing-wrap" id="capabilities" aria-label="Capabilities">
          {capabilities.map(({ icon: Icon, title, description, href }) => (
            <a className="landing-capability" href={href} key={title}>
              <span className="landing-symbol"><Icon size={20} strokeWidth={1.65} aria-hidden="true" /></span>
              <div><h2>{title}</h2><p>{description}</p></div>
              <ArrowDownRight size={16} aria-hidden="true" className="landing-capability-arrow" />
            </a>
          ))}
        </section>

      </main>

      <footer className="landing-footer landing-wrap">
        <a className="landing-logo" href="/" aria-label="TraceX home"><BrandMark size={40} /></a>
        <a href="#security">Security &amp; privacy</a>
      </footer>
    </div>
  );
}

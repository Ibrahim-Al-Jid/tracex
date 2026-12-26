import { ArrowLeft, Fingerprint, FolderLock, ScanLine } from "lucide-react";
import type { ReactNode } from "react";
import { Link } from "react-router";
import "./sign-in.css";

export function AuthLayout({ children }: { children: ReactNode }) {
  return (
    <div className="auth-shell">
      <a href="#auth-main" className="skip-link">Skip to content</a>
      <header className="auth-header">
        <nav aria-label="Site">
          <Link to="/" className="auth-brand" aria-label="TraceX home">Trace<span>X</span></Link>
          <Link to="/" className="auth-back"><ArrowLeft size={16} aria-hidden="true" /> Back to home</Link>
        </nav>
      </header>
      <main id="auth-main" tabIndex={-1} className="auth-layout">
        <div className="auth-form-surface">{children}</div>
        <aside className="auth-context" aria-label="About TraceX">
          <span className="auth-context-icon"><ScanLine size={20} aria-hidden="true" /></span>
          <h2>Review code.<br />Follow the evidence.</h2>
          <ul>
            <li><FolderLock size={16} aria-hidden="true" /> Private projects and read-only GitHub access.</li>
            <li><Fingerprint size={16} aria-hidden="true" /> Findings tied to the source and checks that produced them.</li>
          </ul>
        </aside>
      </main>
    </div>
  );
}

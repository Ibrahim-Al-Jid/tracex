import { ArrowLeft } from "lucide-react";
import { Link } from "react-router";
import { PublicHeader } from "../../modules/authentication/pages/PublicHeader";
import "../../modules/landing/styles/landing.css";

export function NotFoundPage() {
  return (
    <div className="landing">
      <PublicHeader />
      <main className="login-main landing-wrap">
        <div className="not-found-panel">
          <img className="not-found-art" src="/images/trace-reference.webp" alt="" />
          <div className="not-found-content">
            <p aria-hidden="true" className="not-found-code">404</p>
            <h1 className="text-3xl font-semibold tracking-tight">Page not found</h1>
            <p className="mt-3 max-w-xs text-sm text-fg-muted">The page may have moved or the address may be incorrect.</p>
            <Link className="landing-button mt-6" to="/">
              <ArrowLeft size={16} aria-hidden="true" /> Go to the home page
            </Link>
          </div>
        </div>
      </main>
    </div>
  );
}

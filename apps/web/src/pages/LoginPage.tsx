import { ArrowLeft } from "lucide-react";
import { Link, useSearchParams } from "react-router";
import { BrandMark } from "../components/BrandMark";
import { AuthPanel } from "../features/auth/AuthPanel";
import "./landing.css";

export function LoginPage() {
  const [params, setParams] = useSearchParams();
  const askedMode = params.get("mode");
  const mode = askedMode === "register" || askedMode === "reset" ? askedMode : "signin";

  return (
    <div className="landing login-page">
      <header className="login-header landing-wrap">
        <Link className="landing-logo" to="/" aria-label="TraceX home">
          <BrandMark size={29} /><span>Trace<span>X</span></span>
        </Link>
        <Link className="landing-sign-in login-back" to="/"><ArrowLeft size={16} aria-hidden="true" /> Back to home</Link>
      </header>
      <main className="login-main landing-wrap">
        <div className="landing-auth">
          <div className="landing-auth-intro" aria-hidden="true">
            <img className="login-art" src="/images/trace-shield.webp" alt="" width={180} height={197} />
          </div>
          <div className="landing-auth-form">
            <AuthPanel key={mode} mode={mode} onModeChange={(next) => setParams(next === "signin" ? {} : { mode: next })} />
          </div>
        </div>
      </main>
    </div>
  );
}

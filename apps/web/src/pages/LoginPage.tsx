import { useSearchParams } from "react-router";
import { AuthPanel } from "../features/auth/AuthPanel";
import { PublicHeader } from "./PublicHeader";
import "./landing.css";

export function LoginPage() {
  const [params, setParams] = useSearchParams();
  const askedMode = params.get("mode");
  const mode = askedMode === "register" || askedMode === "reset" ? askedMode : "signin";

  return (
    <div className="landing login-page">
      <PublicHeader />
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

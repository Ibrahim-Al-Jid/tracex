import { useSearchParams } from "react-router";
import { BrandMark } from "../../../shared/components/BrandMark";
import { AuthPanel } from "../AuthPanel";
import { PublicHeader } from "./PublicHeader";
import "../../landing/styles/landing.css";
import "./sign-in.css";

export function LoginPage() {
  const [params, setParams] = useSearchParams();
  const askedMode = params.get("mode");
  const mode = askedMode === "register" || askedMode === "reset" ? askedMode : "signin";

  return (
    <div className="landing login-page" data-auth-mode={mode}>
      <PublicHeader />
      <main className="login-main landing-wrap">
        <div className="landing-auth">
          <div className="landing-auth-intro auth-visual" aria-hidden="true">
            <div className="auth-orbit" />
            <BrandMark size={220} className="login-art" />
          </div>
          <div className="landing-auth-form">
            <AuthPanel key={mode} mode={mode} onModeChange={(next) => setParams(next === "signin" ? {} : { mode: next })} />
          </div>
        </div>
      </main>
    </div>
  );
}

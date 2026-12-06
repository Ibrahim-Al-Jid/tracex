import { ArrowLeft } from "lucide-react";
import { Link } from "react-router";
import { BrandMark } from "../components/BrandMark";

export function PublicHeader() {
  return (
    <header className="login-header landing-wrap">
      <Link className="landing-logo" to="/" aria-label="TraceX home">
        <BrandMark size={29} /><span>Trace<span>X</span></span>
      </Link>
      <Link className="landing-sign-in login-back" to="/"><ArrowLeft size={16} aria-hidden="true" /> Back to home</Link>
    </header>
  );
}

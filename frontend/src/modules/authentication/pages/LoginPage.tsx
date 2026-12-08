import { useSearchParams } from "react-router";
import { AuthPanel } from "../AuthPanel";
import { AuthLayout } from "./AuthLayout";

export function LoginPage() {
  const [params, setParams] = useSearchParams();
  const askedMode = params.get("mode");
  const mode = askedMode === "register" || askedMode === "reset" ? askedMode : "signin";

  return (
    <AuthLayout>
      <AuthPanel key={mode} mode={mode} onModeChange={(next) => setParams(next === "signin" ? {} : { mode: next })} />
    </AuthLayout>
  );
}

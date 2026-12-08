// Owner 2, P2: the reset-confirm screen (ADR-015, ADR-021). The link carries a single-use token; the API sets the
// password and signs out every session of the account.
import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { useForm } from "react-hook-form";
import { Link, useSearchParams } from "react-router";
import { z } from "zod";
import { ApiError } from "../../../shared/api/errors";
import { confirmPasswordReset } from "../api";
import { BrandMark } from "../../../shared/components/BrandMark";
import { Button } from "../../../shared/ui/forms/button";
import { Input } from "../../../shared/ui/forms/input";
import { Label } from "../../../shared/ui/forms/label";
import { useApiClient } from "../../../shared/api/useApiClient";
import { describeError } from "../../../shared/utilities/errors";
import { PublicHeader } from "./PublicHeader";
import "../../landing/styles/landing.css";

// Client validation is feedback only. The server enforces the policy (12 to 128 characters) before it spends the token.
const schema = z.object({
  password: z.string().min(12, "Use at least 12 characters.").max(128, "Use at most 128 characters."),
});
type Values = z.infer<typeof schema>;

function ResetLayout({ children }: { children: ReactNode }) {
  return (
    <div className="landing login-page">
      <PublicHeader />
      <main className="login-main landing-wrap">
        <div className="landing-auth">
          <div className="landing-auth-intro" aria-hidden="true">
            <BrandMark size={220} className="login-art" />
          </div>
          <div className="landing-auth-form">
            <div className="reset-content">{children}</div>
          </div>
        </div>
      </main>
    </div>
  );
}

/** The two answers a refused token can get, kept apart from an ordinary failure so the screen can say what to do next. */
function resetError(e: unknown): { message: string; requestNew: boolean } {
  if (e instanceof ApiError && e.code === "invalid_reset_token") {
    return { message: "This reset link is invalid or has expired.", requestNew: true };
  }
  if (e instanceof ApiError && e.code === "weak_password") return { message: e.message, requestNew: false };
  return { message: describeError(e), requestNew: false };
}

export function ResetConfirmPage() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const client = useApiClient();
  const [done, setDone] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const doneHeading = useRef<HTMLHeadingElement>(null);
  const { register, handleSubmit, formState: { errors, isSubmitting } } = useForm<Values>({ resolver: zodResolver(schema) });

  // The form is replaced by the outcome, so focus moves to it rather than being left on a control that no longer exists.
  useEffect(() => {
    if (done) doneHeading.current?.focus();
  }, [done]);

  if (token === "") {
    return (
      <ResetLayout>
        <h1 className="text-2xl font-semibold">Reset link is incomplete</h1>
        <p role="alert" className="mt-2 text-sm text-fg-muted">
          This address has no reset token in it. Open the link from the reset email, or request a new one.
        </p>
        <p className="mt-4 text-sm">
          <Link to="/login?mode=reset" className="landing-button landing-button--compact">Request a new reset link</Link>
        </p>
      </ResetLayout>
    );
  }

  if (done) {
    return (
      <ResetLayout>
        <h1 ref={doneHeading} tabIndex={-1} className="text-2xl font-semibold focus:outline-none">Password changed</h1>
        <p className="mt-2 text-sm text-fg-muted">
          Your new password is set and every other session was signed out. Sign in with the new password.
        </p>
        <Link to="/login" className="landing-button landing-button--compact mt-4">Sign in</Link>
      </ResetLayout>
    );
  }

  const submit = handleSubmit(async (v) => {
    setError(null);
    try {
      await confirmPasswordReset(client, token, v.password);
      setDone(true);
    } catch (e) {
      setError(e);
    }
  });
  const failure = error === null ? null : resetError(error);

  return (
    <ResetLayout>
      <h1 className="text-2xl font-semibold">Set a new password</h1>
      <p className="mt-2 text-sm text-fg-muted">
        The link works once and expires. If it has expired, request a new one from the sign-in screen.
      </p>

      <form className="reset-form" noValidate onSubmit={submit} aria-label="Reset your password">
        <Label htmlFor="reset-password">New password</Label>
        <Input
          id="reset-password"
          type="password"
          autoComplete="new-password"
          aria-describedby={errors.password ? "reset-hint reset-password-error" : "reset-hint"}
          aria-invalid={errors.password ? true : undefined}
          {...register("password")}
        />
        <p id="reset-hint" className="mt-1 text-xs text-fg-subtle">12 to 128 characters.</p>
        {errors.password && <p id="reset-password-error" role="alert" className="mt-1 text-sm text-danger">{errors.password.message}</p>}
        {failure !== null && (
          <p role="alert" className="mt-1 text-sm text-danger">
            {failure.message}{" "}
            {failure.requestNew && <Link to="/login?mode=reset" className="reset-link inline-flex min-h-6 items-center">Request a new reset link</Link>}
          </p>
        )}
        <Button type="submit" className="mt-3" disabled={isSubmitting}>{isSubmitting ? "Saving..." : "Set new password"}</Button>
      </form>

      <p className="mt-4 text-sm">
        <Link to="/login" className="reset-link inline-flex min-h-6 items-center">Back to sign in</Link>
      </p>
    </ResetLayout>
  );
}

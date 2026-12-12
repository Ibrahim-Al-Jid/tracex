// Owner 2, P2: the reset-confirm screen (ADR-015, ADR-021). The link carries a single-use token; the API sets the
// password and signs out every session of the account.
import { zodResolver } from "@hookform/resolvers/zod";
import { useEffect, useRef, useState } from "react";
import { useForm } from "react-hook-form";
import { Link, useSearchParams } from "react-router";
import { z } from "zod";
import { ApiError } from "../../../shared/api/errors";
import { confirmPasswordReset } from "../api";
import { Button } from "../../../shared/ui/forms/button";
import { Input } from "../../../shared/ui/forms/input";
import { Label } from "../../../shared/ui/forms/label";
import { useApiClient } from "../../../shared/api/useApiClient";
import { describeDisplayError } from "../../../shared/utilities/errors";
import { AuthLayout } from "./AuthLayout";
import { ErrorNotice } from "../../../shared/ui/feedback/error-notice";

// Client validation is feedback only. The server enforces the policy (12 to 128 characters) before it spends the token.
const schema = z.object({
  password: z.string().min(12, "Use at least 12 characters.").max(128, "Use at most 128 characters."),
});
type Values = z.infer<typeof schema>;

/** The two answers a refused token can get, kept apart from an ordinary failure so the screen can say what to do next. */
function resetError(e: unknown): { message: string; requestNew: boolean } {
  if (e instanceof ApiError && e.code === "invalid_reset_token") {
    return { message: "This reset link is invalid or has expired.", requestNew: true };
  }
  if (e instanceof ApiError && e.code === "weak_password") return { message: e.message, requestNew: false };
  return { message: describeDisplayError(e), requestNew: false };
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
      <AuthLayout>
        <h1 className="auth-title">Reset link is incomplete</h1>
        <ErrorNotice
          tone="muted"
          live="status"
          className="mt-2 text-sm"
          message="This address has no reset token in it. Open the link from the reset email, or request a new one."
        />
        <p className="mt-4 text-sm">
          <Link to="/login?mode=reset" className="auth-text-action">Request a new reset link</Link>
        </p>
      </AuthLayout>
    );
  }

  if (done) {
    return (
      <AuthLayout>
        <h1 ref={doneHeading} tabIndex={-1} className="auth-title">Password changed</h1>
        <p className="mt-2 text-sm text-fg-muted">
          Your new password is set and every other session was signed out. Sign in with the new password.
        </p>
        <Link to="/login" className="auth-text-action mt-4 inline-flex">Sign in</Link>
      </AuthLayout>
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
    <AuthLayout>
      <h1 className="auth-title">Set a new password</h1>
      <p className="mt-2 text-sm text-fg-muted">
        The link works once and expires. If it has expired, request a new one from the sign-in screen.
      </p>

      <form className="auth-fields mt-5" noValidate onSubmit={submit} aria-label="Reset your password">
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
        {errors.password && <ErrorNotice id="reset-password-error" className="mt-1 text-sm" message={errors.password.message} />}
        {failure !== null && (
          <ErrorNotice
            className="mt-1 text-sm"
            message={
              <>
                {failure.message}{" "}
                {failure.requestNew && <Link to="/login?mode=reset" className="auth-text-action inline-flex min-h-6 items-center">Request a new reset link</Link>}
              </>
            }
          />
        )}
        <Button type="submit" className="mt-3" disabled={isSubmitting}>{isSubmitting ? "Saving..." : "Set new password"}</Button>
      </form>

      <p className="mt-4 text-sm">
        <Link to="/login" className="auth-text-action inline-flex min-h-6 items-center">Back to sign in</Link>
      </p>
    </AuthLayout>
  );
}

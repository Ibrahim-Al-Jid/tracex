import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Eye, EyeOff } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useLocation, useNavigate } from "react-router";
import { z } from "zod";
import { register as registerAccount, requestPasswordReset, signIn } from "./api";
import { Button } from "../../shared/ui/forms/button";
import { Input } from "../../shared/ui/forms/input";
import { Label } from "../../shared/ui/forms/label";
import { useApiClient } from "../../shared/api/useApiClient";
import { clearAccountData, sessionKey } from "./session-cache";
import { describeDisplayError } from "../../shared/utilities/errors";
import { ErrorNotice } from "../../shared/ui/feedback/error-notice";

// Client validation is feedback only. The server enforces the rules (12 to 128 characters).
const email = z.string().trim().min(1, "Enter your email.").email("Enter a valid email.");
const password = z.string().min(12, "Use at least 12 characters.").max(128, "Use at most 128 characters.");
const usernameField = z.string().trim().regex(/^[a-z0-9][a-z0-9_.-]{2,31}$/i, "Use 3–32 letters, numbers, periods, dashes or underscores.");
/**
 * Where a sign-in lands: the path the session guard turned the reader away from, when there is one. Only a path on
 * this site counts, so a crafted state cannot send a fresh sign-in somewhere else.
 */
function returnTo(state: unknown): string {
  const from = (state as { from?: unknown } | null)?.from;
  return typeof from === "string" && from.startsWith("/") && !from.startsWith("//") ? from : "/home";
}

const loginSchema = z.object({ email: z.string().trim().min(1, "Enter your username or email.").max(254),
  password: z.string().min(1, "Enter your password.") });
const registerSchema = z.object({ email, password, username: usernameField, display_name: z.string().trim().max(100) });
const resetSchema = z.object({ email });
type Mode = "signin" | "register" | "reset";

export function AuthPanel({ mode, onModeChange }: { mode: Mode; onModeChange: (mode: Mode) => void }) {
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const [showPassword, setShowPassword] = useState(false);
  const client = useApiClient();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const from = returnTo(useLocation().state);
  const schema = mode === "signin" ? loginSchema : mode === "register" ? registerSchema : resetSchema;
  const { register, handleSubmit, formState: { errors, isSubmitting } } =
    useForm<{ email: string; password?: string; username?: string; display_name?: string }>({ resolver: zodResolver(schema) });

  const submit = handleSubmit(async (v) => {
    setError(null);
    setNotice(null);
    try {
      if (mode === "reset") {
        await requestPasswordReset(client, v.email);
        setNotice("If an account exists for this email, a reset link has been sent. Open the link to choose a new password.");
      } else if (mode === "register") {
        // Registering signs the person in: the route sets the session cookie. This used to be followed by a sign-in
        // call, and a failure in that second call left an account nobody could enter.
        await registerAccount(client, { email: v.email, password: v.password ?? "", username: v.username, display_name: v.display_name });
        client.reset();  // the cookie changed, so the cached CSRF token is stale
      } else {
        await signIn(client, { identifier: v.email, password: v.password ?? "" });
      }
      if (mode === "reset") return;
      clearAccountData(queryClient);
      await queryClient.invalidateQueries({ queryKey: sessionKey });
      await navigate(from, { replace: true });
    } catch (e) {
      setError(e);
    }
  });

  const title = { signin: "Sign in", register: "Create account", reset: "Reset password" }[mode];
  const description = {
    signin: "Sign in to access your projects and security reviews.",
    register: "Create your account to start reviewing source code.",
    reset: "Enter your email to request a password reset link.",
  }[mode];
  return (
    <form className="auth-fields" noValidate onSubmit={submit} aria-label={title}>
      <div>
        <h1 className="auth-title">{title}</h1>
        <p className="auth-description">{description}</p>
      </div>
      {mode === "register" && (
        <>
          <div>
            <Label htmlFor="auth-name">Name</Label>
            <Input id="auth-name" autoComplete="name" placeholder="Optional" aria-describedby={errors.display_name ? "auth-name-error" : undefined}
              aria-invalid={errors.display_name ? true : undefined} {...register("display_name")} />
            {errors.display_name && <ErrorNotice id="auth-name-error" className="mt-1 text-sm" message={errors.display_name.message} />}
          </div>
          <div>
            <Label htmlFor="auth-username">Username</Label>
            <Input id="auth-username" autoComplete="username" autoCapitalize="none" aria-describedby={errors.username ? "auth-username-error" : undefined}
              aria-invalid={errors.username ? true : undefined} {...register("username")} />
            {errors.username && <ErrorNotice id="auth-username-error" className="mt-1 text-sm" message={errors.username.message} />}
          </div>
        </>
      )}
      <div>
        <Label htmlFor="auth-email">{mode === "signin" ? "Username or email" : "Email"}</Label>
        <Input id="auth-email" type={mode === "signin" ? "text" : "email"} autoComplete={mode === "signin" ? "username" : "email"}
          autoCapitalize="none" aria-invalid={errors.email ? true : undefined} aria-describedby={errors.email ? "auth-email-error" : undefined} {...register("email")} />
        {errors.email && <ErrorNotice id="auth-email-error" className="mt-1 text-sm" message={errors.email.message} />}
      </div>
      {mode !== "reset" && (
        <div>
          <div className="flex flex-wrap items-baseline justify-between gap-x-2">
            <Label htmlFor="auth-password">Password</Label>
            {mode === "signin" && <button type="button" className="auth-text-action min-h-6 text-sm" onClick={() => onModeChange("reset")}>Forgot password</button>}
          </div>
          <div className="auth-password-field">
            <Input id="auth-password" type={showPassword ? "text" : "password"} autoComplete={mode === "register" ? "new-password" : "current-password"}
              aria-describedby={errors.password ? "auth-password-error" : mode === "register" ? "auth-password-hint" : undefined}
              aria-invalid={errors.password ? true : undefined} {...register("password")} />
            <button type="button" className="auth-password-toggle" onClick={() => setShowPassword(!showPassword)}
              aria-label={showPassword ? "Hide password" : "Show password"} aria-controls="auth-password">
              {showPassword ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
            </button>
          </div>
          {errors.password
            ? <ErrorNotice id="auth-password-error" className="mt-1 text-sm" message={errors.password.message} />
            : mode === "register" && <p id="auth-password-hint" className="mt-1 text-xs text-fg-muted">12 to 128 characters.</p>}
        </div>
      )}
      {error !== null && <ErrorNotice className="mt-1 text-sm" message={describeDisplayError(error)} />}
      {notice !== null && <p role="status" className="mt-1 text-sm">{notice}</p>}
      <Button type="submit" className="auth-submit" disabled={isSubmitting}>
        {isSubmitting ? { signin: "Signing in…", register: "Creating account…", reset: "Sending request…" }[mode] : title}
        <ArrowRight size={16} aria-hidden="true" />
      </Button>
      {mode === "signin" && <span className="sr-only" aria-live="polite">{isSubmitting ? "Signing in…" : ""}</span>}
      <div className="auth-switch flex flex-wrap items-center gap-x-2 text-sm text-fg-muted">
        {mode === "signin" ? (
          <>New to TraceX? <button type="button" className="auth-text-action min-h-6" onClick={() => onModeChange("register")}>Create an account</button></>
        ) : (
          <button type="button" className="auth-text-action min-h-6" onClick={() => onModeChange("signin")}>Back to sign in</button>
        )}
      </div>
    </form>
  );
}

import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Eye, EyeOff } from "lucide-react";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router";
import { z } from "zod";
import { register as registerAccount, requestPasswordReset, signIn } from "./api";
import { Button } from "../../shared/ui/forms/button";
import { Input } from "../../shared/ui/forms/input";
import { Label } from "../../shared/ui/forms/label";
import { useApiClient } from "../../shared/api/useApiClient";
import { clearAccountData, sessionKey } from "./session-cache";
import { describeError } from "../../shared/utilities/errors";

// Client validation is feedback only. The server enforces the rules (12 to 128 characters).
const email = z.string().trim().min(1, "Enter your email.").email("Enter a valid email.");
const password = z.string().min(12, "Use at least 12 characters.").max(128, "Use at most 128 characters.");
const usernameField = z.string().trim().regex(/^[a-z0-9][a-z0-9_.-]{2,31}$/i, "Use 3–32 letters, numbers, periods, dashes or underscores.");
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
        await registerAccount(client, { email: v.email, password: v.password ?? "", username: v.username, display_name: v.display_name });
      }
      if (mode === "reset") return;
      await signIn(client, { identifier: v.email, password: v.password ?? "" });
      clearAccountData(queryClient);
      await queryClient.invalidateQueries({ queryKey: sessionKey });
      await navigate("/home", { replace: true });
    } catch (e) {
      setError(e);
    }
  });

  const title = { signin: "Sign in", register: "Create account", reset: "Reset password" }[mode];
  return (
    <form className="mt-6 max-w-sm" noValidate onSubmit={submit} aria-label={title}>
      <h1 className="text-2xl font-semibold">{title}</h1>
      {mode === "register" && (
        <>
          <Label htmlFor="auth-name">Name</Label>
          <Input id="auth-name" autoComplete="name" {...register("display_name")} />
          {errors.display_name && <p role="alert" className="mt-1 text-sm text-danger">{errors.display_name.message}</p>}
          <Label htmlFor="auth-username">Username</Label>
          <Input id="auth-username" autoComplete="username" aria-invalid={errors.username ? true : undefined} {...register("username")} />
          {errors.username && <p role="alert" className="mt-1 text-sm text-danger">{errors.username.message}</p>}
        </>
      )}
      <Label htmlFor="auth-email">{mode === "signin" ? "Username or email" : "Email"}</Label>
      <Input id="auth-email" type={mode === "signin" ? "text" : "email"} autoComplete={mode === "signin" ? "username" : "email"}
        autoCapitalize="none" aria-invalid={errors.email ? true : undefined} {...register("email")} />
      <p role={errors.email ? "alert" : undefined} className="mt-1 text-sm text-danger">{errors.email?.message}</p>
      {mode !== "reset" && (
        <>
          <Label htmlFor="auth-password">Password</Label>
          <div className="auth-password-field">
            <Input id="auth-password" type={showPassword ? "text" : "password"} autoComplete={mode === "register" ? "new-password" : "current-password"}
              aria-invalid={errors.password ? true : undefined} {...register("password")} />
            <button type="button" className="auth-password-toggle" onClick={() => setShowPassword(!showPassword)}
              aria-label={showPassword ? "Hide password" : "Show password"} aria-controls="auth-password">
              {showPassword ? <EyeOff size={16} aria-hidden="true" /> : <Eye size={16} aria-hidden="true" />}
            </button>
          </div>
          <p role={errors.password ? "alert" : undefined} className="mt-1 text-sm text-danger">{errors.password?.message}</p>
        </>
      )}
      {error !== null && <p role="alert" className="mt-1 text-sm text-danger">{describeError(error)}</p>}
      {notice !== null && <p role="status" className="mt-1 text-sm">{notice}</p>}
      <Button type="submit" className="mt-3 auth-submit" disabled={isSubmitting} data-pending={isSubmitting}>
        {mode === "signin" && isSubmitting ? "Signing in…" : title}
        {mode === "signin" && (isSubmitting ? <span className="auth-submit-spinner" aria-hidden="true" /> : <ArrowRight size={16} aria-hidden="true" />)}
      </Button>
      {mode === "signin" && <span className="sr-only" aria-live="polite">{isSubmitting ? "Signing in…" : ""}</span>}
      <div className="mt-4 flex gap-4 text-sm">
        {mode !== "signin" && <button type="button" className="inline-flex min-h-6 items-center underline" onClick={() => onModeChange("signin")}>Back to sign in</button>}
        {mode === "signin" && <button type="button" className="inline-flex min-h-6 items-center underline" onClick={() => onModeChange("register")}>Create an account</button>}
        {mode === "signin" && <button type="button" className="inline-flex min-h-6 items-center underline" onClick={() => onModeChange("reset")}>Forgot password</button>}
      </div>
    </form>
  );
}

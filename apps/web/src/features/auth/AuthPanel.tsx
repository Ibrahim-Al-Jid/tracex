import { zodResolver } from "@hookform/resolvers/zod";
import { useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useForm } from "react-hook-form";
import { useNavigate } from "react-router";
import { z } from "zod";
import { register as registerAccount, requestPasswordReset, signIn } from "../../api/client";
import { Button } from "../../components/ui/button";
import { Input } from "../../components/ui/input";
import { Label } from "../../components/ui/label";
import { useApiClient } from "../../hooks/useApiClient";
import { describeError } from "../../lib/errors";

// Client validation is feedback only. The server enforces the rules (12 to 128 characters).
const email = z.string().trim().min(1, "Enter your email.").email("Enter a valid email.");
const password = z.string().min(12, "Use at least 12 characters.").max(128, "Use at most 128 characters.");
const loginSchema = z.object({ email, password: z.string().min(1, "Enter your password.") });
const registerSchema = z.object({ email, password });
const resetSchema = z.object({ email });
type Mode = "signin" | "register" | "reset";

export function AuthPanel() {
  const [mode, setMode] = useState<Mode>("signin");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<unknown>(null);
  const client = useApiClient();
  const queryClient = useQueryClient();
  const navigate = useNavigate();
  const schema = mode === "signin" ? loginSchema : mode === "register" ? registerSchema : resetSchema;
  const { register, handleSubmit, reset, formState: { errors, isSubmitting } } =
    useForm<{ email: string; password?: string }>({ resolver: zodResolver(schema) });

  const switchTo = (m: Mode) => { setMode(m); setError(null); setNotice(null); reset(); };
  const submit = handleSubmit(async (v) => {
    setError(null);
    setNotice(null);
    try {
      if (mode === "reset") {
        await requestPasswordReset(client, v.email);
        setNotice("If an account exists for this email, a reset link has been sent. Open the link to choose a new password.");
      } else if (mode === "register") {
        await registerAccount(client, { email: v.email, password: v.password ?? "" });
        await signIn(client, { email: v.email, password: v.password ?? "" });
        await queryClient.invalidateQueries({ queryKey: ["session"] });
        await navigate("/projects");
      } else {
        await signIn(client, { email: v.email, password: v.password ?? "" });
        await queryClient.invalidateQueries({ queryKey: ["session"] });
        await navigate("/projects");
      }
    } catch (e) {
      setError(e);
    }
  });

  const title = { signin: "Sign in", register: "Create account", reset: "Reset password" }[mode];
  return (
    <form className="mt-6 max-w-sm" noValidate onSubmit={submit} aria-label={title}>
      <h2 className="text-lg font-medium">{title}</h2>
      <Label htmlFor="auth-email">Email</Label>
      <Input id="auth-email" type="email" autoComplete="email" aria-invalid={errors.email ? true : undefined} {...register("email")} />
      <p role={errors.email ? "alert" : undefined} className="mt-1 text-sm text-danger">{errors.email?.message}</p>
      {mode !== "reset" && (
        <>
          <Label htmlFor="auth-password">Password</Label>
          <Input id="auth-password" type="password" autoComplete={mode === "register" ? "new-password" : "current-password"}
            aria-invalid={errors.password ? true : undefined} {...register("password")} />
          <p role={errors.password ? "alert" : undefined} className="mt-1 text-sm text-danger">{errors.password?.message}</p>
        </>
      )}
      {error !== null && <p role="alert" className="mt-1 text-sm text-danger">{describeError(error)}</p>}
      {notice !== null && <p role="status" className="mt-1 text-sm">{notice}</p>}
      <Button type="submit" className="mt-3" disabled={isSubmitting}>{title}</Button>
      <div className="mt-4 flex gap-4 text-sm">
        {mode !== "signin" && <button type="button" className="inline-flex min-h-6 items-center underline" onClick={() => switchTo("signin")}>Back to sign in</button>}
        {mode === "signin" && <button type="button" className="inline-flex min-h-6 items-center underline" onClick={() => switchTo("register")}>Create an account</button>}
        {mode === "signin" && <button type="button" className="inline-flex min-h-6 items-center underline" onClick={() => switchTo("reset")}>Forgot password</button>}
      </div>
    </form>
  );
}

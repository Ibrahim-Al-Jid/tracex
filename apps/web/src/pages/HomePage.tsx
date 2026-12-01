import { AuthPanel } from "../features/auth/AuthPanel";

export function HomePage() {
  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className="text-2xl font-semibold">TraceX</h1>
      <p className="mt-2">Evidence-first security review of source code.</p>
      <AuthPanel />
    </main>
  );
}

export function HomePage() {
  return (
    <main className="mx-auto max-w-xl p-8">
      <h1 className="text-2xl font-semibold">TraceX</h1>
      <p className="mt-2">Evidence-first security review of source code.</p>
      {/* /auth/* routes are served by the API, so this is a full page navigation, not a client route. */}
      <a className="mt-4 inline-block rounded-md bg-brand px-4 py-2 text-brand-foreground" href="/auth/login">Sign in</a>
    </main>
  );
}

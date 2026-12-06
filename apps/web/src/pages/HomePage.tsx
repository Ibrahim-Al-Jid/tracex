// Owner 2, B1: the public landing page. It says what the product reviews, what it does not do and what happens to the
// code, then hands the visitor to the sign-in form. The engine's stages are not a newcomer's business on the way in:
// one scope line says what is analysed, and the report says the rest once there is a report.
import { BrandMark } from "../components/BrandMark";
import { AuthPanel } from "../features/auth/AuthPanel";

const inputs = [
  "A ZIP archive of a JavaScript or TypeScript codebase: up to 50 MiB compressed, 250 MiB expanded and 10,000 entries.",
  "A GitHub repository through a read-only installation, pinned to the commit you choose.",
  "It analyses Express applications and npm dependencies today. Other frameworks are recorded as unsupported in the coverage.",
];

const limits = [
  "It does not run your code. It reads a snapshot, statically.",
  "It does not claim to find everything. The coverage record says what was not checked, and the report repeats it.",
  "It does not send source to a model unless the account has a ready connection and code sharing on; a scan with neither stays deterministic.",
  "It does not replace a human review.",
];

const privacy = [
  "Projects are private to the account that owns them, and one review runs at a time per account in this phase.",
  "Evidence is stored as locators and content digests, not as source snippets.",
  "Code sharing is off by default, and turning it off stops the remaining model tasks of a running review.",
  "Deleting a project starts a 48-hour restore window; after it, a maintenance pass removes the project's data.",
];

export function HomePage() {
  return (
    <div className="min-h-dvh bg-canvas text-fg">
      <header className="border-b border-border">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center gap-3 px-4 py-4">
          <span className="flex items-center gap-2 text-sm font-semibold tracking-tight"><BrandMark size={20} /> TraceX</span>
          {/* A plain anchor: this is a jump within the page, not a route change. */}
          <a href="#sign-in" className="inline-flex min-h-6 items-center text-sm text-fg-muted underline hover:text-fg">
            Sign in
          </a>
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-4 py-10">
        <div className="grid gap-10 lg:grid-cols-[minmax(0,1fr)_22rem] lg:items-start">
          <div>
            <h1 className="text-3xl font-semibold tracking-tight">Evidence-first security review of source code</h1>
            <p className="mt-3 max-w-2xl text-sm text-fg-muted">
              Upload a codebase, TraceX runs registered analysers inside a sandbox, and every finding in the report points
              to evidence (file, line, digest) and a coverage record that says what was and was not checked.
            </p>

            <section aria-labelledby="inputs-h" className="mt-8">
              <h2 id="inputs-h" className="text-lg font-semibold">What you can review</h2>
              <ul className="mt-3 space-y-2 text-sm text-fg-muted">
                {inputs.map((item) => <li key={item} className="flex gap-2"><span aria-hidden="true" className="mt-2 size-1.5 shrink-0 rounded-full bg-accent" />{item}</li>)}
              </ul>
            </section>

            <section aria-labelledby="limits-h" className="mt-8">
              <h2 id="limits-h" className="text-lg font-semibold">What it does not do</h2>
              <ul className="mt-3 space-y-2 text-sm text-fg-muted">
                {limits.map((item) => <li key={item} className="flex gap-2"><span aria-hidden="true" className="mt-2 size-1.5 shrink-0 rounded-full bg-warn" />{item}</li>)}
              </ul>
            </section>

            <section aria-labelledby="privacy-h" className="mt-8">
              <h2 id="privacy-h" className="text-lg font-semibold">Your code stays yours</h2>
              <ul className="mt-3 space-y-2 text-sm text-fg-muted">
                {privacy.map((item) => <li key={item} className="flex gap-2"><span aria-hidden="true" className="mt-2 size-1.5 shrink-0 rounded-full bg-ok" />{item}</li>)}
              </ul>
            </section>
          </div>

          <section id="sign-in" aria-label="Sign in" className="rounded-lg border border-border bg-surface p-5">
            <p className="text-sm text-fg-muted">Sign in to start a review, or create an account with an email address.</p>
            <AuthPanel />
          </section>
        </div>
      </main>
    </div>
  );
}

import { Link } from "react-router";

export function NotFoundPage() {
  return (
    <main className="p-8">
      <h1 className="text-xl font-semibold">Page not found</h1>
      <Link className="underline" to="/">Go to the home page</Link>
    </main>
  );
}

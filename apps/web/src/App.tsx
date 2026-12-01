import { useCallback, useEffect, useState } from "react";
import { ApiClient, ApiError, createProject, listProjects, type Project } from "./api/client";

type State = { kind: "loading" } | { kind: "signed-out" } | { kind: "error"; message: string } | { kind: "ready"; projects: Project[] };

export function App({ client }: { client: ApiClient }) {
  const [state, setState] = useState<State>({ kind: "loading" });
  const [name, setName] = useState("");

  const load = useCallback(async () => {
    try {
      setState({ kind: "ready", projects: (await listProjects(client)).items });
    } catch (e) {
      if (e instanceof ApiError && e.status === 401) setState({ kind: "signed-out" });
      else setState({ kind: "error", message: e instanceof ApiError ? `${e.message} (ref ${e.requestId ?? "n/a"})` : "Something went wrong." });
    }
  }, [client]);

  useEffect(() => {
    void load();
  }, [load]);

  if (state.kind === "loading") return <p role="status">Loading…</p>;
  if (state.kind === "signed-out") return <a href="/api/auth/login">Sign in</a>;
  if (state.kind === "error") return <p role="alert">{state.message}</p>;

  return (
    <main>
      <nav aria-label="Projects">
        <ul>{state.projects.map((p) => <li key={p.id}>{p.name}</li>)}</ul>
      </nav>
      <form
        onSubmit={async (ev) => {
          ev.preventDefault();
          try {
            await createProject(client, name.trim());
            setName("");
            await load();
          } catch (e) {
            setState({ kind: "error", message: e instanceof ApiError ? e.message : "Something went wrong." });
          }
        }}
      >
        <label>Project name <input value={name} onChange={(e) => setName(e.target.value)} required maxLength={120} /></label>
        <button type="submit">New Project</button>
      </form>
    </main>
  );
}

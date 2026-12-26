import { useEffect } from "react";
import { useLocation } from "react-router";
import { useCachedProject } from "../../modules/projects";

/**
 * NFR-004: the document says which page it is.
 *
 * Every address used to hand the browser the same title, `TraceX`, which is a Level A failure of WCAG 2.2 (2.4.2 Page
 * Titled): a reader with several tabs open, or a screen reader announcing the window, cannot tell one screen from
 * another. The title is derived from the address, so a route cannot be added without one: an address nobody named gets
 * the not-found title, which is also true of it.
 *
 * The project screens carry the project's name, because "Overview" alone does not say whose overview. The name is read
 * from the cache the workspace already filled, not fetched again: a title never costs a request.
 */
const FIXED: Record<string, string> = {
  "/": "TraceX",
  "/login": "Sign in",
  "/reset/confirm": "Reset your password",
  "/home": "Home",
  "/home/projects": "Projects",
  "/models": "Models",
  "/profile": "Profile",
  "/settings/models": "Model settings",
  "/settings/github": "GitHub settings",
  "/settings/code-sharing": "Code sharing settings",
  "/settings/appearance": "Appearance settings",
};

/** The screens under a project, by the part of the address that follows the project's id. */
const PROJECT: [RegExp, string][] = [
  [/^\/overview$/, ""],
  [/^\/settings$/, "Settings"],
  [/^\/intake$/, "Intake"],
  [/^\/intake\/source$/, "Source"],
  [/^\/intake\/contract$/, "Contract"],
  [/^\/intake\/observations$/, "Observations"],
  [/^\/intake\/policies$/, "Policies"],
  [/^\/intake\/links$/, "Links"],
  [/^\/intake\/.*$/, "Intake"],
  [/^\/assets\/[^/]+\/contract$/, "Asset contract"],
  [/^\/reviews$/, "Reviews"],
  [/^\/reviews\/[^/]+$/, "Review"],
  [/^\/findings\/[^/]+$/, "Finding"],
  [/^\/evidence$/, "Evidence"],
  [/^\/coverage$/, "Coverage"],
  [/^\/scans\/[^/]+$/, "Scan"],
  [/^\/scans\/[^/]+\/report$/, "Report"],
];

const BRAND = "TraceX";

/** The title an address gets, given the project it belongs to when it belongs to one. */
export function titleFor(pathname: string, projectName?: string): string {
  const fixed = FIXED[pathname];
  if (fixed !== undefined) return fixed === BRAND ? BRAND : `${fixed} · ${BRAND}`;
  const match = /^\/projects\/([^/]+)(\/.*)?$/.exec(pathname);
  if (match === null) return `Not found · ${BRAND}`;
  const rest = match[2] ?? "/overview";
  const label = PROJECT.find(([pattern]) => pattern.test(rest))?.[1] ?? "Project";
  const name = projectName?.trim() || "Project";
  return label === "" ? `${name} · ${BRAND}` : `${label} · ${name} · ${BRAND}`;
}

function TitleText({ text }: { text: string }) {
  useEffect(() => {
    document.title = text;
  }, [text]);
  return null;
}

/** Every address the session gate does not stand in front of. The workspace names its own screens. */
export function PublicTitle() {
  const { pathname } = useLocation();
  if (isWorkspace(pathname)) return null;
  return <TitleText text={titleFor(pathname)} />;
}

/** The screens behind the session gate, where a project's name is readable. */
export function WorkspaceTitle({ projectId }: { projectId?: string }) {
  const { pathname } = useLocation();
  if (projectId === undefined) return <TitleText text={titleFor(pathname)} />;
  return <ProjectTitle pathname={pathname} projectId={projectId} />;
}

function ProjectTitle({ pathname, projectId }: { pathname: string; projectId: string }) {
  const name = useCachedProject(projectId);
  return <TitleText text={titleFor(pathname, name)} />;
}

/** The addresses the workspace owns: `/home`, `/models`, `/projects`, `/profile` and `/settings`. */
export function isWorkspace(pathname: string): boolean {
  return ["/home", "/models", "/projects", "/profile", "/settings"].some(
    (prefix) => pathname === prefix || pathname.startsWith(`${prefix}/`),
  );
}

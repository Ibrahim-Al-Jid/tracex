/**
 * The human name and meaning of a check, so a finding can lead with what the issue is instead of its registry key.
 *
 * The API sends weakness ids (`WK-001`) and capability ids (`CAP-WK-001-express-session`), never titles; the titles
 * live in the backend's knowledge registry. This is that registry's public face:
 *   - the `title` of each weakness is copied exactly from `engine/weaknesses/*.json`;
 *   - the `meaning` is a shortened paraphrase of that record's `description`, not a quotation - the registry's own
 *     sentences are longer and name evidence predicates and limitations this screen does not show;
 *   - each capability is mapped to the weakness named by its `weakness_id` in `engine/checks/<check-id>/check.json`.
 * `rule-names.drift.test.ts` reads both directories and fails if a copied name or mapping stops matching the registry,
 * because a hand-copied list goes stale silently otherwise. A code this build does not know is not named here, and the
 * screens show it as itself, labeled - a missing name is stated, never invented.
 */

export interface RuleName {
  /** The registry's own name for the issue, e.g. "Session cookie without the Secure attribute". */
  title: string;
  /** What the check observed, in one plain sentence, from the registry's description. */
  meaning: string;
}

const RULES: Record<string, RuleName> = {
  "WK-001": {
    title: "Session cookie without the Secure attribute",
    meaning: "The session configuration disables the Secure attribute, so the session cookie may be sent over unencrypted connections.",
  },
  "WK-002": {
    title: "Vulnerable dependency",
    meaning: "A resolved package version in the lockfile matches a published advisory in the pinned advisory snapshot.",
  },
  "WK-003": {
    title: "Reviewed configuration",
    meaning: "Package settings that weaken supply-chain control: install-time lifecycle scripts and unpinned dependency ranges.",
  },
  "WK-014": {
    title: "Session cookie without the HttpOnly attribute",
    meaning: "The session configuration disables the HttpOnly attribute, so page scripts can read the session cookie.",
  },
  "WK-015": {
    title: "Development error handler or debug mode enabled",
    meaning: "A development error handler or debug mode is enabled in the source configuration.",
  },
  "WK-016": {
    title: "Permissive CORS policy with credentials",
    meaning: "Any requesting origin is reflected together with credentials, so any website can make credentialed cross-origin requests.",
  },
  "WK-017": {
    title: "Dependency from a non-registry source",
    meaning: "A dependency points at a git repository, tarball, local path or shorthand instead of a registry version, so it is not covered by registry integrity data or advisory matching.",
  },
  "WK-018": {
    title: "Lockfile resolves a package without TLS",
    meaning: "The lockfile resolves a package from an http:// or git:// URL, so the download can be read or replaced on the network path.",
  },
  "WK-019": {
    title: "npm configuration weakens transport security",
    meaning: "An .npmrc turns TLS certificate checking off or points the registry at an http:// URL.",
  },
  "WK-020": {
    title: "Python index configuration weakens transport security",
    meaning: "A pip config or a requirements option names an http:// index or trusts a host, so a download can be read or replaced on the network path.",
  },
  "WK-021": {
    title: "Python install-time hook",
    meaning: "setup.py defines a cmdclass hook, or pyproject.toml declares one, so code of the package's choosing runs at install time.",
  },
  "WK-022": {
    title: "Unpinned Python requirement",
    meaning: "A requirement declares no version at all, so what is installed is whatever the index serves that day.",
  },
  "WK-023": {
    title: "Python dependency from a non-registry source",
    meaning: "A requirement points at a URL, a VCS, a local path or an editable install, so it is not covered by registry integrity data or advisory matching.",
  },
  "WK-025": {
    title: "Secret committed in source",
    meaning: "A file in the uploaded source contains a value that looks like a credential: a cloud access key, an API key or a token.",
  },
  "WK-026": {
    title: "Container image runs as root",
    meaning: "A Dockerfile sets USER root or never sets USER at all, so a process that escapes its application runs with the image's own privileges.",
  },
};

/** Each capability checks for one weakness; the id alone says nothing a reader can use. */
const CAPABILITY_TO_WEAKNESS: Record<string, string> = {
  "CAP-WK-001-django-cookie-secure": "WK-001",
  "CAP-WK-001-flask-cookie-secure": "WK-001",
  "CAP-WK-002-pypi-lockfile": "WK-002",
  "CAP-WK-014-django-cookie-httponly": "WK-014",
  "CAP-WK-014-flask-cookie-httponly": "WK-014",
  "CAP-WK-015-django-debug": "WK-015",
  "CAP-WK-015-flask-debug": "WK-015",
  "CAP-WK-016-django-cors": "WK-016",
  "CAP-WK-016-fastify-cors": "WK-016",
  "CAP-WK-016-flask-cors": "WK-016",
  "CAP-WK-016-koa-cors": "WK-016",
  "CAP-WK-016-nestjs-cors": "WK-016",
  "CAP-WK-001-express-session": "WK-001",
  "CAP-WK-002-npm-lockfile": "WK-002",
  "CAP-WK-003-npm-lifecycle-script": "WK-003",
  "CAP-WK-003-npm-unpinned-range": "WK-003",
  "CAP-WK-014-express-session-httponly": "WK-014",
  "CAP-WK-015-errorhandler-unconditional": "WK-015",
  "CAP-WK-016-cors-any-origin-credentials": "WK-016",
  "CAP-WK-017-npm-non-registry-dependency": "WK-017",
  "CAP-WK-018-npm-insecure-lockfile-source": "WK-018",
  "CAP-WK-018-pypi-insecure-lockfile-source": "WK-018",
  "CAP-WK-019-npm-insecure-npmrc": "WK-019",
  "CAP-WK-020-pypi-insecure-index-url": "WK-020",
  "CAP-WK-021-pypi-install-hook": "WK-021",
  "CAP-WK-022-pypi-unpinned-range": "WK-022",
  "CAP-WK-023-pypi-non-registry-dependency": "WK-023",
  "CAP-WK-025-aws-access-token": "WK-025",
  "CAP-WK-025-generic-api-key": "WK-025",
  "CAP-WK-026-dockerfile-root-user": "WK-026",
};

const CHECK_CONTEXT: Record<string, string> = {
  django: "Django", flask: "Flask", fastify: "Fastify", koa: "Koa", nestjs: "NestJS", pypi: "PyPI",
};

/** The human title of a weakness id, or null when this build does not know the code. */
export function ruleTitle(weaknessId: string): string | null {
  return RULES[weaknessId]?.title ?? null;
}

/** The one-line meaning of a weakness id, or null when this build does not know the code. */
export function ruleMeaning(weaknessId: string): string | null {
  return RULES[weaknessId]?.meaning ?? null;
}

/** The human title of the issue a capability checks for, or null when this build does not know the code. */
export function checkTitle(checkId: string): string | null {
  const weaknessId = CAPABILITY_TO_WEAKNESS[checkId];
  return weaknessId === undefined ? null : ruleTitle(weaknessId);
}

/**
 * What to show when a code is the only thing there is: the code itself, plainly labeled, so a name the registry has
 * and this build does not is read as something to look up, never as nothing.
 */
export function codeAsLabel(code: string): string {
  return code;
}

/** What a screen shows for a check id: its human title when known, and the id itself, labeled, when it is not. */
export function checkLabel(checkId: string): string {
  const title = checkTitle(checkId);
  if (title === null) return `${checkId} (no name recorded in this build)`;
  const context = CHECK_CONTEXT[checkId.split("-", 4)[3] ?? ""];
  return context ? `${title} (${context})` : title;
}

import { checkWeaknesses, weaknesses } from "../../../generated/security-catalog";

// Stored reports carry identifiers. These labels describe this build's catalogue.
const CHECK_CONTEXT: Record<string, string> = {
  django: "Django", flask: "Flask", fastify: "Fastify", koa: "Koa", nestjs: "NestJS", pypi: "PyPI",
};

/** The human title of a weakness id, or null when this build does not know the code. */
export function ruleTitle(weaknessId: string): string | null {
  return Object.hasOwn(weaknesses, weaknessId) ? weaknesses[weaknessId]?.title ?? null : null;
}

/** The one-line meaning of a weakness id, or null when this build does not know the code. */
export function ruleMeaning(weaknessId: string): string | null {
  return Object.hasOwn(weaknesses, weaknessId) ? weaknesses[weaknessId]?.meaning ?? null : null;
}

/** The human title of the issue a capability checks for, or null when this build does not know the code. */
export function checkTitle(checkId: string): string | null {
  const weaknessId = Object.hasOwn(checkWeaknesses, checkId) ? checkWeaknesses[checkId] : undefined;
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

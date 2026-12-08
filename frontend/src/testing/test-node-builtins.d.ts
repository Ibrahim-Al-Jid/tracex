/**
 * The two Node built-ins one test needs, declared here because this package type-checks with the browser lib only and
 * does not depend on @types/node. Nothing in src/ may import these outside a test: the app itself is browser code.
 */
declare module "node:fs" {
  export function readdirSync(path: string): string[];
  export function readFileSync(path: string, encoding: "utf8"): string;
}

declare module "node:child_process" {
  export function execFileSync(file: string, args: string[]): unknown;
}

declare const process: { cwd(): string; execPath: string };

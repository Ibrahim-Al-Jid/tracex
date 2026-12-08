import { readFileSync, readdirSync } from "node:fs";
import { join, posix } from "node:path";
import { cwd } from "node:process";
import ts from "typescript";
import { it } from "vitest";

const root = join(cwd(), "src");

function sourcePaths(folder = "") {
  return readdirSync(join(root, folder), { withFileTypes: true }).flatMap((item) => {
    const path = posix.join(folder, item.name);
    if (item.isDirectory()) return sourcePaths(path);
    return /\.(ts|tsx)$/.test(path) && !/\.test\./.test(path) ? [path] : [];
  });
}

function localImports(path) {
  const source = ts.createSourceFile(path, readFileSync(join(root, path), "utf8"), ts.ScriptTarget.Latest, true);
  const imports = [];
  function visit(node) {
    const module = ts.isImportDeclaration(node) || ts.isExportDeclaration(node)
      ? node.moduleSpecifier
      : ts.isCallExpression(node) && node.expression.kind === ts.SyntaxKind.ImportKeyword ? node.arguments[0] : undefined;
    if (module && ts.isStringLiteral(module) && module.text.startsWith(".") && !module.text.endsWith(".css")) {
      imports.push(module.text);
    }
    ts.forEachChild(node, visit);
  }
  visit(source);
  return imports;
}

it("keeps local source imports resolvable, acyclic and within the dependency direction", () => {
  const paths = new Set(sourcePaths());
  const graph = new Map();
  for (const from of paths) {
    graph.set(from, localImports(from).map((specifier) => {
      const stem = posix.join(posix.dirname(from), specifier);
      const to = [stem, `${stem}.ts`, `${stem}.tsx`, `${stem}.d.ts`, `${stem}/index.ts`, `${stem}/index.tsx`]
        .find((candidate) => paths.has(candidate));
      if (!to) throw new Error(`${from} has an unresolved or incorrectly cased import ${specifier}`);
      if (/^(shared|design-system)\//.test(from) && /^(app|modules)\//.test(to)) {
        throw new Error(`${from} cannot depend on ${to}`);
      }
      return to;
    }));
  }

  const active = new Set();
  const visited = new Set();
  function walk(path) {
    if (active.has(path)) throw new Error(`Circular dependency through ${[...active, path].join(" → ")}`);
    if (visited.has(path)) return;
    active.add(path);
    for (const next of graph.get(path) ?? []) walk(next);
    active.delete(path);
    visited.add(path);
  }
  for (const path of paths) walk(path);
});

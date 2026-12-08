"""Count cross-module imports that reach into a module's files instead of its public door.

A module is a folder under frontend/src/modules. An import counts when the file it resolves to sits inside
modules/<M>/ and the importing file is outside modules/<M>/, unless the target is that module's index.ts, which is the
public surface item 1 added.

Three numbers, because the list and the checker use different scopes:
  all                   every import kind, test files and type-only imports included
  production            the same, with test files left out
  module-to-module      production only, and only where the importer is itself inside another module
"""

import os
import re
import sys

root = sys.argv[1] if len(sys.argv) > 1 else "frontend/src"
SPEC = re.compile(r'(?P<pre>from\s+"|import\(\s*"|import\s+")(?P<spec>[^"]+)(?P<post>")')
EXT = ("", ".ts", ".tsx", "/index.ts", "/index.tsx")


def files():
    for dirpath, dirnames, names in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in ("node_modules", "dist")]
        for name in names:
            if name.endswith((".ts", ".tsx")):
                yield os.path.normpath(os.path.join(dirpath, name))


def resolve(directory, spec):
    path = os.path.normpath(os.path.join(directory, spec))
    for ext in EXT:
        if os.path.isfile(path + ext):
            return os.path.normpath(path + ext)
    return None


def module_of(path):
    parts = os.path.relpath(path, root).split(os.sep)
    return parts[1] if parts and parts[0] == "modules" and len(parts) > 1 else None


all_sites = []
for path in files():
    directory = os.path.dirname(path)
    own = module_of(path)
    source = open(path).read()
    for match in SPEC.finditer(source):
        spec = match.group("spec")
        if not spec.startswith("."):
            continue
        target = resolve(directory, spec)
        if target is None:
            continue
        target_module = module_of(target)
        if target_module is None or target_module == own:
            continue
        if target == os.path.join(root, "modules", target_module, "index.ts"):
            continue
        all_sites.append((path, target, own, target_module))

production = [s for s in all_sites if ".test." not in s[0]]
between_modules = [s for s in production if s[2] is not None]

print(f"all: {len(all_sites)}")
print(f"production: {len(production)}")
print(f"module-to-module excluding tests: {len(between_modules)}")
for site in between_modules[:20]:
    print("  ", os.path.relpath(site[0], root), "->", os.path.relpath(site[1], root))

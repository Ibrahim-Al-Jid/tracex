"""Static Python symbols, local imports and the Flask and Django route links the index can see."""

from __future__ import annotations

import ast
from io import StringIO
from pathlib import PurePosixPath

from tracex.deterministic.vocabulary import ecosystems
from tracex.modules.code_intelligence.model import CodeIndex, IndexedEdge, IndexedFile, IndexedSymbol
from tracex.modules.ingestion.snapshot import Snapshot

FUNCTIONS = (ast.FunctionDef, ast.AsyncFunctionDef)
ROUTE_METHODS = {"route", "get", "post", "put", "patch", "delete"}


def _edge(index: CodeIndex, source: IndexedSymbol, target: IndexedSymbol | None, relation: str, reason: str) -> None:
    index.edges.append(IndexedEdge(source.key, relation, target.key if target else None,
                                   "resolved" if target else "unresolved", source.path, source.start_line,
                                   None if target else reason))


def _module_target(path: str, module: str, level: int, modules: dict[str, dict[str, IndexedSymbol]]) -> str | None:
    parts = PurePosixPath(path).parts[:-1]
    if level and level > len(parts):
        return None
    suffix = tuple(module.split(".")) if module else ()
    prefixes = (parts[:len(parts) + 1 - level],) if level else ((), ("src",))
    candidates: list[str] = []
    for prefix in prefixes:
        stem = "/".join(prefix + suffix)
        candidates.extend((f"{stem}.py", f"{stem}/__init__.py") if stem else ("__init__.py",))
    matches = [candidate for candidate in candidates if candidate in modules]
    return matches[0] if len(matches) == 1 else None


def _owner_is_router(owner: ast.expr | None, routers: set[str], bound_names: set[str]) -> bool:
    """Whether the object in `@thing.route(...)` can be a Flask router.

    A router does not have to be built in the file that decorates with it: a blueprint is usually created in one module
    and imported where its views live, and an app object is imported the same way. Anything the module imported can
    therefore be the object, and the decorator's own shape is what keeps the reading honest.
    """
    if isinstance(owner, ast.Name):
        return owner.id in routers or owner.id in bound_names
    return (isinstance(owner, ast.Attribute) and isinstance(owner.value, ast.Name)
            and owner.value.id in bound_names)


def _route_decorator(decorator: ast.expr, routers: set[str], bound_names: set[str]) -> ast.Attribute | None:
    fn = decorator.func if isinstance(decorator, ast.Call) else decorator
    if isinstance(fn, ast.Attribute) and fn.attr in ROUTE_METHODS and _owner_is_router(fn.value, routers, bound_names):
        return fn
    return None


def _handler_target(handler: ast.expr | None, path: str, modules: dict[str, dict[str, IndexedSymbol]],
                    bindings: dict[str, IndexedSymbol],
                    module_aliases: dict[str, dict[str, IndexedSymbol]]) -> IndexedSymbol | None:
    """The symbol a route hands to, including the class a class-based view is built from."""
    if isinstance(handler, ast.Name):
        return modules[path].get(handler.id) or bindings.get(handler.id)
    if isinstance(handler, ast.Attribute):
        if isinstance(handler.value, ast.Name):
            if handler.attr == "as_view":
                return modules[path].get(handler.value.id) or bindings.get(handler.value.id)
            return module_aliases.get(handler.value.id, {}).get(handler.attr)
        return None
    if isinstance(handler, ast.Call):
        fn = handler.func
        if isinstance(fn, ast.Attribute) and fn.attr == "as_view":
            return _handler_target(fn.value, path, modules, bindings, module_aliases)
        if isinstance(fn, ast.Name):
            return modules[path].get(fn.id) or bindings.get(fn.id)
    return None


def add_python_index(index: CodeIndex, snapshot: Snapshot, max_file_bytes: int) -> None:
    trees: dict[str, ast.Module] = {}
    modules: dict[str, dict[str, IndexedSymbol]] = {}
    methods: dict[str, dict[str, IndexedSymbol]] = {}
    text_lines: dict[str, list[bytes]] = {}
    offsets: dict[str, list[int]] = {}

    def symbol(path: str, name: str, kind: str, node: ast.stmt | ast.expr) -> IndexedSymbol:
        lines = text_lines[path]
        first, last = node.lineno, node.end_lineno or node.lineno
        start = offsets[path][first - 1] + len(lines[first - 1][:node.col_offset].decode("utf-8"))
        end = offsets[path][last - 1] + len(lines[last - 1][:(node.end_col_offset or 0)].decode("utf-8"))
        return IndexedSymbol(f"{path}:{kind}:{name}:{start}", path, name, kind, first, last, start, end,
                             kind in ("class", "function") and not name.startswith("_"))

    for file in sorted(snapshot.files, key=lambda entry: entry.path):
        if file.language != "python":
            continue
        path = file.path
        if ecosystems().dependency_dirs.intersection(PurePosixPath(path).parts[:-1]):
            index.files.append(IndexedFile(path, file.digest, "python", "unsupported", "generated_or_vendored"))
            continue
        if file.size > max_file_bytes:
            index.files.append(IndexedFile(path, file.digest, "python", "unsupported", "file_too_large"))
            continue
        try:
            source = (snapshot.root / path).read_bytes().decode("utf-8-sig")
            tree = ast.parse(source)
        except (SyntaxError, ValueError, RecursionError) as error:
            line = getattr(error, "lineno", None) or 1
            index.files.append(IndexedFile(path, file.digest, "python", "failed", "parser_errors",
                                           ({"code": "python_parse_error", "line": line},)))
            continue
        trees[path] = tree
        lines = StringIO(source, newline="").readlines()
        text_lines[path] = [line.encode("utf-8") for line in lines]
        offsets[path] = [0]
        for line in lines:
            offsets[path].append(offsets[path][-1] + len(line))
        index.files.append(IndexedFile(path, file.digest, "python", "parsed"))
        module = IndexedSymbol(f"{path}:module", path, path, "module", 1, max(1, len(lines)), 0, len(source))
        local = modules[path] = {"": module}
        methods[path] = {}
        index.symbols.append(module)
        for node in tree.body:
            if isinstance(node, (*FUNCTIONS, ast.ClassDef)):
                declaration = symbol(path, node.name, "class" if isinstance(node, ast.ClassDef) else "function", node)
                local.setdefault(node.name, declaration)
                index.symbols.append(declaration)
                if isinstance(node, ast.ClassDef):
                    for child in node.body:
                        if not isinstance(child, FUNCTIONS):
                            continue
                        method = symbol(path, f"{node.name}.{child.name}", "method", child)
                        index.symbols.append(method)
                        methods[path][f"{node.name}.{child.name}"] = method

    for path, tree in trees.items():
        bindings: dict[str, IndexedSymbol] = {}
        module_aliases: dict[str, dict[str, IndexedSymbol]] = {}
        flask_factories: set[str] = set()
        flask_aliases: set[str] = set()
        django_routes: set[str] = set()
        bound_names: set[str] = set()
        for item in ast.walk(tree):
            if not isinstance(item, (ast.Import, ast.ImportFrom)):
                continue
            for alias in item.names:
                base = (item.module or "") if isinstance(item, ast.ImportFrom) else alias.name
                level = item.level if isinstance(item, ast.ImportFrom) else 0
                name = alias.asname or (alias.name if isinstance(item, ast.ImportFrom) else alias.name.split(".")[0])
                bound_names.add(name)
                if base == "flask" and not level:
                    if isinstance(item, ast.Import):
                        flask_aliases.add(name)
                    elif alias.name in ("Flask", "Blueprint"):
                        flask_factories.add(name)
                if isinstance(item, ast.ImportFrom) and base == "django.urls" and not level and alias.name in ("path", "re_path"):
                    django_routes.add(name)
                mod = _module_target(path, base, level, modules)
                member = alias.name if isinstance(item, ast.ImportFrom) else ""
                submodule = _module_target(path, ".".join(filter(None, (base, member))), level, modules) if member else None
                if mod or submodule or level:
                    importer = symbol(path, name, "import", item)
                    index.symbols.append(importer)
                    target = modules[mod].get(member) if mod else None
                    if not target and submodule:
                        target = modules[submodule][""]
                    _edge(index, importer, target, "imports", "target_not_in_snapshot")
                    if target:
                        bindings[name] = target
                        if target.kind == "module":
                            module_aliases[name] = modules[target.path]
                elif base:
                    index.external_modules.append({"path": path, "specifier": base, "line": item.lineno})

        routers: set[str] = set()
        for node in tree.body:
            if not isinstance(node, ast.Assign) or not isinstance(node.value, ast.Call):
                continue
            factory = node.value.func
            local_factory = isinstance(factory, ast.Name) and factory.id in flask_factories
            module_factory = (isinstance(factory, ast.Attribute) and isinstance(factory.value, ast.Name)
                              and factory.value.id in flask_aliases and factory.attr in ("Flask", "Blueprint"))
            if local_factory or module_factory:
                routers.update(target.id for target in node.targets if isinstance(target, ast.Name))

        for node in tree.body:
            if not isinstance(node, FUNCTIONS):
                continue
            for decorator in node.decorator_list:
                if _route_decorator(decorator, routers, bound_names) is None:
                    continue
                route = symbol(path, node.name, "route", decorator)
                index.symbols.append(route)
                _edge(index, route, modules[path].get(node.name), "handled_by", "handler_not_resolved")

        # Class-based views decorate their methods rather than a free function, and the route belongs to the method.
        for cls in tree.body:
            if not isinstance(cls, ast.ClassDef):
                continue
            for child in cls.body:
                if not isinstance(child, FUNCTIONS):
                    continue
                for decorator in child.decorator_list:
                    if _route_decorator(decorator, routers, bound_names) is None:
                        continue
                    route = symbol(path, f"{cls.name}.{child.name}", "route", decorator)
                    index.symbols.append(route)
                    _edge(index, route, methods[path].get(f"{cls.name}.{child.name}"), "handled_by",
                          "handler_not_resolved")

        # The same route written as a call: `app.add_url_rule("/x", "x", handler)` or with `view_func=`, which is how a
        # class-based view is mounted.
        for item in ast.walk(tree):
            if not (isinstance(item, ast.Call) and isinstance(item.func, ast.Attribute)
                    and item.func.attr == "add_url_rule"
                    and _owner_is_router(item.func.value, routers, bound_names)):
                continue
            handler: ast.expr | None = item.args[2] if len(item.args) >= 3 else None
            for keyword in item.keywords:
                if keyword.arg == "view_func":
                    handler = keyword.value
            rule = item.args[0] if item.args else None
            name = rule.value if isinstance(rule, ast.Constant) and isinstance(rule.value, str) else "add_url_rule"
            route = symbol(path, name, "route", item)
            index.symbols.append(route)
            _edge(index, route, _handler_target(handler, path, modules, bindings, module_aliases), "handled_by",
                  "handler_not_resolved")

        for item in ast.walk(tree):
            if not (isinstance(item, ast.Call) and isinstance(item.func, ast.Name)
                    and item.func.id in django_routes and len(item.args) >= 2):
                continue
            route = symbol(path, "django.url", "route", item)
            index.symbols.append(route)
            _edge(index, route, _handler_target(item.args[1], path, modules, bindings, module_aliases), "handled_by",
                  "handler_not_resolved")

    if trees or any(file.language == "python" for file in snapshot.files):
        index.parser_version += "+python-ast-2"

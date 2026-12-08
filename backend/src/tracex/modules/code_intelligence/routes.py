"""Express route and middleware extraction, the third pass of the index.

A route is claimed only when the call is made on an object the earlier passes identified as a router; anything
else is left alone rather than guessed at.
"""
from __future__ import annotations

from tracex.modules.code_intelligence.extract import FileFacts, _is_inline_function, _split_args, _sym
from tracex.modules.code_intelligence.model import CodeIndex, IndexedEdge, IndexedSymbol

HTTP_METHODS = {"get", "post", "put", "delete", "patch", "all", "options", "head"}
ROUTER_FACTORIES = {"express", "Router"}


def _routes(
    index: CodeIndex, facts: FileFacts, local: dict[str, IndexedSymbol], scope: dict[str, tuple[str, IndexedSymbol | None, str | None]]
) -> None:
    tokens, src, path = facts.tokens, facts.text, facts.path
    routers = {name for name, s in local.items() if s.kind == "router"}
    routers |= {name for name, (st, sym, _m) in scope.items() if st == "resolved" and sym is not None and sym.kind == "router"}
    if not routers:
        return
    n = len(tokens)
    for i in range(n - 3):
        t = tokens[i]
        if not (
            t.kind == "ident"
            and t.value in routers
            and tokens[i + 1].value == "."
            and tokens[i + 2].kind == "ident"
            and tokens[i + 3].value == "("
            and tokens[i + 3].pair > 0
        ):
            continue
        if i > 0 and tokens[i - 1].value in (".", "?."):
            continue
        method = tokens[i + 2].value
        if method not in HTTP_METHODS and method not in ("use", "route"):
            continue
        open_idx = i + 3
        close = tokens[open_idx].pair
        args = _split_args(tokens, open_idx)
        kind = "middleware" if method == "use" else "route"
        path_text, start_arg, computed = "/", 0, False
        if args:
            a, b = args[0]
            first = tokens[a]
            if (
                b - a == 1
                and (first.kind == "str" or (first.kind == "tmpl" and not first.interpolated))
                or b - a == 1
                and first.kind == "regex"
            ):
                path_text, start_arg = first.value, 1
            elif method != "use" and not _is_inline_function(tokens, a, b):
                path_text, start_arg, computed = "<computed>", 1, True
        label = method.upper() if method != "route" else "ROUTE"
        sym = _sym(path, f"{label} {path_text}", kind, t.start, tokens[close].end, src)
        index.symbols.append(sym)
        line = t.line

        def edge(rel: str, target: IndexedSymbol | None, reason: str | None = None, line: int = line, sym: IndexedSymbol = sym) -> None:
            index.edges.append(
                IndexedEdge(
                    sym.key,
                    rel,
                    target.key if target else None,
                    "resolved" if target else "unresolved",
                    path,
                    line,
                    None if target else reason,
                )
            )

        if computed:
            edge("path_defined_by", None, "computed_route_path")
        if method == "route":
            edge("handled_by", None, "chained_route_not_followed")
            continue
        for a, b in args[start_arg:]:
            first = tokens[a]
            line = first.line
            if _is_inline_function(tokens, a, b):
                anon = _sym(path, f"<handler@{first.line}>", "function", first.start, tokens[b - 1].end, src)
                index.symbols.append(anon)
                edge("handled_by", anon, line=line)
                continue
            head_name = first.value if first.kind == "ident" else None
            if head_name is None:
                edge("handled_by", None, "unsupported_handler_expression", line=line)
                continue
            is_call = b - a >= 2 and tokens[a + 1].value in ("(", ".")
            target = local.get(head_name)
            state = scope.get(head_name)
            if target is not None and not (b - a >= 2 and tokens[a + 1].value == "."):
                edge("mounts" if target.kind == "router" and method == "use" else "handled_by", target, line=line)
            elif state is not None and state[0] == "external":
                continue  # library middleware: listed in external_modules, not an unknown edge
            elif state is not None and state[0] == "resolved" and state[1] is not None and not (b - a >= 2 and tokens[a + 1].value == "."):
                edge("mounts" if state[1].kind == "router" and method == "use" else "handled_by", state[1], line=line)
            else:
                edge("handled_by", None, "handler_not_found_in_snapshot" if not is_call else "call_not_resolved", line=line)

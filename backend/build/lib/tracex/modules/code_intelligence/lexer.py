"""A small JavaScript / TypeScript tokenizer (standard library only).

It is not a full parser. It understands comments, string and template literals, regex literals and
brackets well enough to find declarations, imports and Express calls without being fooled by text inside
strings or comments. Anything it cannot tokenize cleanly becomes a ``LexError`` that the indexer records
as a parser error for that file; the file is then reported as ``failed``, never silently skipped.
"""

from __future__ import annotations

from dataclasses import dataclass

PUNCT3 = {"===", "!==", "...", "**=", "<<=", ">>=", ">>>", "&&=", "||=", "??="}
PUNCT2 = {
    "=>",
    "==",
    "!=",
    "<=",
    ">=",
    "&&",
    "||",
    "??",
    "?.",
    "++",
    "--",
    "+=",
    "-=",
    "*=",
    "/=",
    "%=",
    "&=",
    "|=",
    "^=",
    "<<",
    ">>",
    "**",
}
# After these words a "/" starts a regular expression, not a division.
REGEX_AFTER_WORDS = {"return", "typeof", "instanceof", "in", "of", "new", "delete", "void", "throw", "case", "do", "else", "yield", "await"}
OPEN = {"(": ")", "[": "]", "{": "}"}
CLOSE = {v: k for k, v in OPEN.items()}


@dataclass(frozen=True)
class Token:
    kind: str  # ident | num | str | tmpl | regex | punct
    value: str  # for str: the decoded-free literal content without quotes; for tmpl: raw text
    start: int
    end: int
    line: int
    pair: int = -1  # for brackets: index of the matching token
    interpolated: bool = False  # template literal containing ${...}


@dataclass(frozen=True)
class LexError:
    code: str
    line: int
    offset: int


def _ident_start(ch: str) -> bool:
    return ch.isalpha() or ch in "_$" or ord(ch) > 127


def _ident_part(ch: str) -> bool:
    return ch.isalnum() or ch in "_$" or ord(ch) > 127


def _skip_template(src: str, i: int) -> tuple[int, bool, int]:
    """src[i] is the opening backtick. Returns (end index after closing tick, interpolated, newlines seen) or -1."""
    n, interpolated, newlines = len(src), False, 0
    i += 1
    while i < n:
        ch = src[i]
        if ch == "\\":
            i += 2
            continue
        if ch == "\n":
            newlines += 1
        if ch == "`":
            return i + 1, interpolated, newlines
        if ch == "$" and i + 1 < n and src[i + 1] == "{":
            interpolated = True
            depth, i = 1, i + 2
            while i < n and depth:
                c = src[i]
                if c in "'\"":
                    q, i = c, i + 1
                    while i < n and src[i] != q:
                        i += 2 if src[i] == "\\" else 1
                    i += 1
                    continue
                if c == "`":
                    end, _, nl = _skip_template(src, i)
                    if end < 0:
                        return -1, interpolated, newlines
                    newlines += nl
                    i = end
                    continue
                if c == "\n":
                    newlines += 1
                depth += (c == "{") - (c == "}")
                i += 1
            if depth:
                return -1, interpolated, newlines
            continue
        i += 1
    return -1, interpolated, newlines


def tokenize(src: str) -> tuple[list[Token], list[LexError]]:
    tokens: list[Token] = []
    errors: list[LexError] = []
    n, i, line = len(src), 0, 1
    stack: list[int] = []
    if src.startswith("#!"):
        while i < n and src[i] != "\n":
            i += 1
    while i < n:
        ch = src[i]
        if ch == "\n":
            line += 1
            i += 1
            continue
        if ch in " \t\r\ufeff":
            i += 1
            continue
        if src.startswith("//", i):
            while i < n and src[i] != "\n":
                i += 1
            continue
        if src.startswith("/*", i):
            end = src.find("*/", i + 2)
            if end < 0:
                errors.append(LexError("unterminated_comment", line, i))
                break
            line += src.count("\n", i, end)
            i = end + 2
            continue
        if ch in "'\"":
            j, buf = i + 1, []
            while j < n and src[j] != ch and src[j] != "\n":
                if src[j] == "\\" and j + 1 < n:
                    buf.append(src[j : j + 2])
                    j += 2
                    continue
                buf.append(src[j])
                j += 1
            if j >= n or src[j] != ch:
                errors.append(LexError("unterminated_string", line, i))
                i = j
                continue
            tokens.append(Token("str", "".join(buf), i, j + 1, line))
            i = j + 1
            continue
        if ch == "`":
            end, interp, nl = _skip_template(src, i)
            if end < 0:
                errors.append(LexError("unterminated_template", line, i))
                break
            tokens.append(Token("tmpl", src[i + 1 : end - 1], i, end, line, interpolated=interp))
            line += nl
            i = end
            continue
        if ch.isdigit() or (ch == "." and i + 1 < n and src[i + 1].isdigit()):
            j = i + 1
            while j < n and (src[j].isalnum() or src[j] in "._"):
                j += 1
            tokens.append(Token("num", src[i:j], i, j, line))
            i = j
            continue
        if _ident_start(ch):
            j = i + 1
            while j < n and _ident_part(src[j]):
                j += 1
            tokens.append(Token("ident", src[i:j], i, j, line))
            i = j
            continue
        if ch == "/":
            prev = tokens[-1] if tokens else None
            regex_ok = (
                prev is None
                or (prev.kind == "punct" and prev.value not in (")", "]", "}"))
                or (prev.kind == "ident" and prev.value in REGEX_AFTER_WORDS)
            )
            if regex_ok:
                j, in_class = i + 1, False
                while j < n and src[j] != "\n":
                    c = src[j]
                    if c == "\\":
                        j += 2
                        continue
                    if c == "[":
                        in_class = True
                    elif c == "]":
                        in_class = False
                    elif c == "/" and not in_class:
                        break
                    j += 1
                if j < n and src[j] == "/":
                    j += 1
                    while j < n and _ident_part(src[j]):
                        j += 1
                    tokens.append(Token("regex", src[i:j], i, j, line))
                    i = j
                    continue
        # punctuation
        three, two = src[i : i + 3], src[i : i + 2]
        text = three if three in PUNCT3 else two if two in PUNCT2 else ch
        idx = len(tokens)
        if text in OPEN:
            stack.append(idx)
        elif text in CLOSE:
            if stack and tokens[stack[-1]].value == CLOSE[text]:
                open_idx = stack.pop()
                tokens[open_idx] = Token(
                    tokens[open_idx].kind,
                    tokens[open_idx].value,
                    tokens[open_idx].start,
                    tokens[open_idx].end,
                    tokens[open_idx].line,
                    pair=idx,
                )
                tokens.append(Token("punct", text, i, i + 1, line, pair=open_idx))
                i += 1
                continue
            errors.append(LexError("unbalanced_bracket", line, i))
            i += 1
            continue
        tokens.append(Token("punct", text, i, i + len(text), line))
        i += len(text)
    for idx in stack:
        errors.append(LexError("unbalanced_bracket", tokens[idx].line, tokens[idx].start))
    return tokens, errors

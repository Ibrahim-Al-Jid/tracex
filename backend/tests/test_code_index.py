"""Code index (TRX-24, TEST-005): inventory, symbols, routes, unknown edges, parser errors, no execution."""
from __future__ import annotations

import hashlib
from pathlib import Path

import pytest
from alembic import command
from sqlalchemy import create_engine, text
from tests.conftest import alembic_config
from tests.helpers import make_world

from tracex.modules.code_intelligence.indexer import index_snapshot, resolve_relative
from tracex.modules.code_intelligence.lexer import tokenize
from tracex.modules.code_intelligence.model import CodeIndex
from tracex.modules.code_intelligence.persist import persist_index
from tracex.modules.ingestion.snapshot import LANGUAGES, Snapshot, SnapshotFile, snapshot_digest

FIXTURE = Path(__file__).parent / "fixtures" / "code_index" / "express_app"
MAX = 1 << 20


def _snapshot(root: Path) -> Snapshot:
    files = [SnapshotFile(p.relative_to(root).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_size,
                          LANGUAGES.get(p.suffix.lower())) for p in sorted(root.rglob("*")) if p.is_file()]
    return Snapshot(root=root, normalized_digest=snapshot_digest(files), files=files, exclusions=[])


@pytest.fixture(scope="module")
def index() -> CodeIndex:
    return index_snapshot(_snapshot(FIXTURE), MAX)


def _names(ix: CodeIndex) -> dict[str, str]:
    return {s.key: s.name for s in ix.symbols}


def _edges(ix: CodeIndex, relation: str | None = None):
    names = _names(ix)
    return [(e.path, names[e.source], e.relation, names.get(e.target) if e.target else None, e.state, e.reason)
            for e in ix.edges if relation is None or e.relation == relation]


def test_inventory_keeps_every_file_with_a_state_and_reason(index):
    states = {f.path: (f.parse_state, f.reason) for f in index.files}
    assert states["app.js"] == ("parsed", None)
    assert states["src/server.ts"] == ("parsed", None)
    assert states["package.json"] == ("unsupported", "not_javascript_or_typescript")
    assert states["bundle.min.js"] == ("unsupported", "generated_or_vendored")
    assert len(index.files) == len(list(p for p in FIXTURE.rglob("*") if p.is_file()))


def test_parser_error_is_visible_and_yields_no_symbols(index):
    broken = next(f for f in index.files if f.path == "broken.js")
    assert broken.parse_state == "failed"
    assert broken.errors and broken.errors[0]["code"] == "unterminated_string"
    assert not [s for s in index.symbols if s.path == "broken.js"]


def test_symbols_have_exact_spans(index):
    sym = next(s for s in index.symbols if s.path == "controllers/auth.js" and s.name == "requireAuth")
    assert (sym.kind, sym.start_line, sym.end_line) == ("function", 1, 4)
    cls = next(s for s in index.symbols if s.name == "Guard")
    assert cls.kind == "class"
    assert any(s.name == "Guard.check" and s.kind == "method" for s in index.symbols)
    src = (FIXTURE / "controllers/auth.js").read_text()
    assert src[sym.start_offset:sym.end_offset].startswith("function requireAuth")
    assert src[sym.start_offset:sym.end_offset].rstrip().endswith("}")


def test_express_routes_and_middleware_are_mapped(index):
    routes = {(s.path, s.name) for s in index.symbols if s.kind == "route"}
    assert ("app.js", "GET /health") in routes
    assert ("routes/users.js", "GET /") in routes
    assert ("routes/users.js", "DELETE /:id") in routes
    assert ("src/server.ts", "GET /ts") in routes
    assert ("app.js", "USE /users") in {(s.path, s.name) for s in index.symbols if s.kind == "middleware"}


def test_text_in_comments_and_strings_is_not_a_route(index):
    assert not any("commented-out" in s.name or "in-a-string" in s.name for s in index.symbols)


def test_cross_file_handler_and_mount_edges_resolve(index):
    handled = _edges(index, "handled_by")
    assert ("routes/users.js", "GET /", "handled_by", "list", "resolved", None) in handled
    assert ("routes/users.js", "POST /", "handled_by", "create", "resolved", None) in handled
    mounts = _edges(index, "mounts")
    assert ("app.js", "USE /users", "mounts", "router", "resolved", None) in mounts


def test_unknown_edges_stay_unresolved_with_a_reason(index):
    unresolved = {(path, rel, reason) for path, _s, rel, _t, state, reason in _edges(index) if state == "unresolved"}
    assert ("app.js", "imports", "dynamic_specifier") in unresolved
    assert ("app.js", "imports", "target_not_in_snapshot") in unresolved
    assert ("app.js", "path_defined_by", "computed_route_path") in unresolved
    assert ("app.js", "handled_by", "handler_not_found_in_snapshot") in unresolved
    assert ("src/server.ts", "imports", "alias_not_resolved") in unresolved
    # a nested dynamic import is still found
    assert ("src/server.ts", "imports", "target_not_in_snapshot") in unresolved
    # no unresolved edge carries a target, and every resolved edge carries one
    for e in index.edges:
        assert (e.state == "resolved") == (e.target is not None)
        assert (e.state == "unresolved") == (e.reason is not None)


def test_external_packages_are_listed_not_edges(index):
    assert index.summary()["external_modules"] == ["express", "helmet"]


def test_duplicate_symbols_are_both_indexed(index):
    assert len([s for s in index.symbols if s.path == "src/util.ts" and s.name == "dup"]) == 2


def test_index_is_deterministic(index):
    again = index_snapshot(_snapshot(FIXTURE), MAX)
    assert again.digest() == index.digest()


@pytest.mark.parametrize("folder", ["node_modules/dep", "dist", "build"])
def test_vendored_and_build_folders_are_excluded_with_reason(tmp_path, folder):
    # created here: .gitignore keeps these folders out of the repository, so they cannot live in a committed fixture
    (tmp_path / folder).mkdir(parents=True)
    (tmp_path / folder / "index.js").write_text("module.exports = 1;\n")
    ix = index_snapshot(_snapshot(tmp_path), MAX)
    assert [(f.parse_state, f.reason) for f in ix.files] == [("unsupported", "generated_or_vendored")]


def test_oversized_file_is_excluded_with_reason(tmp_path):
    (tmp_path / "big.js").write_text("const a = 1;\n" * 100)
    ix = index_snapshot(_snapshot(tmp_path), 50)
    assert ix.files[0].parse_state == "unsupported" and ix.files[0].reason == "file_too_large"


def test_customer_code_is_never_executed(tmp_path):
    marker = tmp_path / "executed.txt"
    (tmp_path / "evil.js").write_text(
        f"require('fs').writeFileSync({str(marker)!r}, 'x');\nmodule.exports = {{}};\n")
    (tmp_path / "package.json").write_text('{"scripts":{"postinstall":"touch executed.txt"}}')
    index_snapshot(_snapshot(tmp_path), MAX)
    assert not marker.exists()


@pytest.mark.parametrize("src,code", [("const a = `x", "unterminated_template"), ("/* never closed", "unterminated_comment"),
                                      ("function f( {", "unbalanced_bracket"), ("a = 1 }", "unbalanced_bracket")])
def test_lexer_reports_malformed_input(src, code):
    assert code in {e.code for e in tokenize(src)[1]}


def test_lexer_distinguishes_regex_from_division():
    tokens, errors = tokenize("const r = /a'b/g; const d = 4 / 2 / 1; const t = `${'`'}`;")
    assert not errors
    assert [t.value for t in tokens if t.kind == "regex"] == ["/a'b/g"]


def test_relative_resolution_is_confined_to_the_snapshot():
    known = {"a/b.ts", "a/c/index.js", "x.js"}
    assert resolve_relative("a/main.js", "./b", known) == "a/b.ts"
    assert resolve_relative("a/main.js", "./c", known) == "a/c/index.js"
    assert resolve_relative("a/main.js", "../x.js", known) == "x.js"
    assert resolve_relative("a/main.js", "../../etc/passwd", known) is None


def test_index_is_persisted_and_scoped_to_the_snapshot(fresh_db_url, index):
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    w = make_world(eng)
    with eng.begin() as c:
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": w["project_id"], "a": w["asset_id"]}).scalar_one()
        av = c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                            "VALUES (:p,:a,'k','v',:dg,1) RETURNING id"), {"p": w["project_id"], "a": art, "dg": "0" * 64}).scalar_one()
        snap = c.execute(text("INSERT INTO source_snapshots(project_id,artifact_version_id,normalized_digest) "
                              "VALUES (:p,:a,'1' || repeat('0', 63)) RETURNING id"), {"p": w["project_id"], "a": av}).scalar_one()
        persist_index(c, w["project_id"], snap, index)
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM indexed_files")).scalar_one() == len(index.files)
        assert c.execute(text("SELECT count(*) FROM indexed_symbols")).scalar_one() == len(index.symbols)
        assert c.execute(text("SELECT count(*) FROM code_edges")).scalar_one() == len(index.edges)
        bad = text("SELECT count(*) FROM code_edges WHERE resolution_state='unresolved' AND target_id IS NOT NULL")
        assert c.execute(bad).scalar_one() == 0
        states = dict(c.execute(text("SELECT path, parse_state FROM indexed_files")).all())
        assert states["broken.js"] == "failed"
def test_an_empty_index_persists_without_error(fresh_db_url):
    """A snapshot with nothing to index must not fail the run.

    An empty parameter sequence is deprecated by SQLAlchemy; it raised through the pipeline as an internal error and
    failed the whole scan, which the WK-014 fixture (one file, no symbols) exposed.
    """
    command.upgrade(alembic_config(fresh_db_url), "head")
    eng = create_engine(fresh_db_url)
    w = make_world(eng)
    with eng.begin() as c:
        art = c.execute(text("INSERT INTO artifacts(project_id,asset_id,kind,label) VALUES (:p,:a,'zip','x') RETURNING id"),
                        {"p": w["project_id"], "a": w["asset_id"]}).scalar_one()
        av = c.execute(text("INSERT INTO artifact_versions(project_id,artifact_id,object_key,object_version,digest,size_bytes) "
                            "VALUES (:p,:a,'k','v',:dg,1) RETURNING id"), {"p": w["project_id"], "a": art, "dg": "0" * 64}).scalar_one()
        snap = c.execute(text("INSERT INTO source_snapshots(project_id,artifact_version_id,normalized_digest) "
                              "VALUES (:p,:a,'2' || repeat('0', 63)) RETURNING id"), {"p": w["project_id"], "a": av}).scalar_one()
        persist_index(c, w["project_id"], snap, CodeIndex())
    with eng.connect() as c:
        assert c.execute(text("SELECT count(*) FROM indexed_files")).scalar_one() == 0
        assert c.execute(text("SELECT count(*) FROM indexed_symbols")).scalar_one() == 0

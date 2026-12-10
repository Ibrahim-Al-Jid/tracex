"""The upload-path predicate (1.6, WK-046): what it reports, and what it accepts as the extension check.

Each test is one case written as a source string, so the boundary is pinned without a fixture. Nothing here imports or
runs anything: the file storage object and the file it saves are names the predicate never resolves.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

PREDICATE = Path(__file__).resolve().parents[1] / "checks" / "upload_path.py"


def _load():
    sys.path.insert(0, str(PREDICATE.parent))
    spec = importlib.util.spec_from_file_location("tracex_upload_path", PREDICATE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_module = _load()
UploadConcept = _module.UploadConcept
unguarded_saves = _module.unguarded_saves

CONCEPT = UploadConcept(
    id="test.upload-served-scriptable-ext",
    weakness_id="WK-046",
    save_calls=_module.SAVE_CALLS,
    served_roots=_module.SERVED_ROOTS,
    scriptable_extensions=_module.SCRIPTABLE,
    extension_calls=_module.EXTENSION_CALLS,
    allow_list_hints=_module.ALLOW_LIST_HINTS,
)


def _findings(source: str) -> list[tuple[str, str, int]]:
    return [(found.function, found.sink, found.line) for found in unguarded_saves(ast.parse(source), CONCEPT)]


def test_a_request_named_upload_saved_into_a_served_directory_is_reported() -> None:
    source = """
@app.route("/upload", methods=["POST"])
def upload():
    file = request.files["upload"]
    file.save(os.path.join(STATIC_DIR, file.filename))
"""
    assert _findings(source) == [("upload", "save", 5)]


def test_a_literal_scriptable_name_written_into_a_served_directory_is_reported() -> None:
    source = """
@app.route("/upload", methods=["POST"])
def upload():
    data = request.files["upload"].read()
    with open(os.path.join(STATIC_DIR, "shell.php"), "wb") as handle:
        handle.write(data)
"""
    assert _findings(source) == [("upload", "open", 5)]


def test_a_served_directory_named_in_a_string_literal_is_reported() -> None:
    source = """
@app.route("/upload", methods=["POST"])
def upload():
    file = request.files["upload"]
    file.save("static/" + file.filename)
"""
    assert _findings(source) == [("upload", "save", 5)]


def test_an_allow_list_that_raises_before_the_save_is_quiet() -> None:
    source = """
@app.route("/upload", methods=["POST"])
def upload():
    file = request.files["upload"]
    extension = file.filename.rsplit(".", 1)[1].lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError("extension not allowed")
    file.save(os.path.join(STATIC_DIR, file.filename))
"""
    assert _findings(source) == []


def test_an_endswith_allow_list_around_the_save_is_quiet() -> None:
    source = """
@app.route("/upload", methods=["POST"])
def upload():
    file = request.files["upload"]
    if file.filename.endswith((".png", ".jpg", ".gif")):
        file.save(os.path.join(STATIC_DIR, file.filename))
"""
    assert _findings(source) == []


def test_a_check_that_only_logs_does_not_count() -> None:
    source = """
@app.route("/upload", methods=["POST"])
def upload():
    file = request.files["upload"]
    extension = file.filename.rsplit(".", 1)[1].lower()
    if extension not in ALLOWED_EXTENSIONS:
        log.warning("odd extension: %s", extension)
    file.save(os.path.join(STATIC_DIR, file.filename))
"""
    assert _findings(source) == [("upload", "save", 8)]


def test_a_check_after_the_save_does_not_count() -> None:
    source = """
@app.route("/upload", methods=["POST"])
def upload():
    file = request.files["upload"]
    file.save(os.path.join(STATIC_DIR, file.filename))
    extension = file.filename.rsplit(".", 1)[1].lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise ValueError("extension not allowed")
"""
    assert _findings(source) == [("upload", "save", 5)]


def test_a_directory_that_is_not_served_is_quiet() -> None:
    source = """
@app.route("/upload", methods=["POST"])
def upload():
    file = request.files["upload"]
    file.save(os.path.join(QUARANTINE, file.filename))
"""
    assert _findings(source) == []


def test_a_harmless_literal_extension_in_a_served_directory_is_quiet() -> None:
    source = """
@app.route("/upload", methods=["POST"])
def upload():
    data = request.files["upload"].read()
    with open(os.path.join(STATIC_DIR, "report.txt"), "wb") as handle:
        handle.write(data)
"""
    assert _findings(source) == []


def test_a_function_that_is_not_a_handler_is_not_reported() -> None:
    source = """
def upload():
    file = request.files["upload"]
    file.save(os.path.join(STATIC_DIR, file.filename))
"""
    assert _findings(source) == []


def test_the_finding_says_what_it_found() -> None:
    found = unguarded_saves(ast.parse("""
@app.route("/upload", methods=["POST"])
def upload():
    file = request.files["upload"]
    file.save(os.path.join(STATIC_DIR, file.filename))
"""), CONCEPT)
    assert [item.message for item in found] == [
        "an upload is saved here into a served directory under a scriptable extension, with no check on it"]

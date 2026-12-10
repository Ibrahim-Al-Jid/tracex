"""The object-loader predicate (1.6, WK-050): what it reports, and what it treats as the safe form.

Each test is one case written as a source string, so the boundary is pinned without a fixture. Nothing here imports or
runs anything: the loader and the request body are names the predicate never resolves.
"""
from __future__ import annotations

import ast
import importlib.util
import sys
from pathlib import Path

PREDICATE = Path(__file__).resolve().parents[1] / "checks" / "object_loader.py"


def _load():
    sys.path.insert(0, str(PREDICATE.parent))
    spec = importlib.util.spec_from_file_location("tracex_object_loader", PREDICATE)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod
    spec.loader.exec_module(mod)
    return mod


_module = _load()
LoaderConcept = _module.LoaderConcept
untrusted_loads = _module.untrusted_loads

CONCEPT = LoaderConcept(
    id="test.unsafe-object-loader-untrusted",
    weakness_id="WK-050",
    load_calls=frozenset({"pickle.loads", "pickle.load", "marshal.loads", "dill.loads", "yaml.load",
                          "yaml.unsafe_load", "jsonpickle.decode", "torch.load", "joblib.load"}),
    data_argument_names=("data", "stream", "file", "f", "string", "s"),
    safe_loaders=_module.SAFE_LOADERS,
    loader_argument="Loader",
    decoders=_module.DECODERS,
)


def _findings(source: str) -> list[tuple[str, str, int]]:
    return [(r.function, r.sink, r.line) for r in untrusted_loads(ast.parse(source), CONCEPT)]


def test_pickle_loads_on_the_request_body_is_reported() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return pickle.loads(request.data)
'''
    assert _findings(source) == [("x", "pickle.loads", 3)]


def test_pickle_loads_on_get_data_is_reported() -> None:
    """The canonical Flask body read is a method call, and it has to be a source or the common case is invisible."""
    source = '''@route("/x", methods=["POST"])
def x():
    return pickle.loads(request.get_data())
'''
    assert _findings(source) == [("x", "pickle.loads", 3)]


def test_a_body_read_through_the_stream_is_reported() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return pickle.loads(request.stream.read())
'''
    assert _findings(source) == [("x", "pickle.loads", 3)]


def test_a_body_decoded_from_base64_is_still_reported() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return pickle.loads(base64.b64decode(request.data))
'''
    assert _findings(source) == [("x", "pickle.loads", 3)]


def test_yaml_load_with_an_explicit_safe_loader_stays_quiet() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return yaml.load(request.data, Loader=yaml.SafeLoader)
'''
    assert _findings(source) == []


def test_the_safe_loader_imported_by_name_stays_quiet() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return yaml.load(request.data, Loader=SafeLoader)
'''
    assert _findings(source) == []


def test_the_safe_loader_in_the_old_positional_argument_stays_quiet() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return yaml.load(request.data, yaml.SafeLoader)
'''
    assert _findings(source) == []


def test_yaml_load_with_full_loader_is_reported() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return yaml.load(request.data, Loader=yaml.FullLoader)
'''
    assert _findings(source) == [("x", "yaml.load", 3)]


def test_yaml_load_without_a_loader_is_reported() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return yaml.load(request.data)
'''
    assert _findings(source) == [("x", "yaml.load", 3)]


def test_safe_load_is_not_a_loader_this_concept_names() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return yaml.safe_load(request.data)
'''
    assert _findings(source) == []


def test_a_constant_payload_is_quiet() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return pickle.loads(b"constant")
'''
    assert _findings(source) == []


def test_json_is_not_a_loader_this_concept_names() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return json.loads(request.data)
'''
    assert _findings(source) == []


def test_the_body_passed_by_keyword_is_reported() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return pickle.loads(data=request.form["d"])
'''
    assert _findings(source) == [("x", "pickle.loads", 3)]


def test_a_body_read_into_a_local_name_is_reported() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    body = request.get_data()
    return marshal.loads(body)
'''
    assert _findings(source) == [("x", "marshal.loads", 4)]


def test_an_uploaded_file_handed_to_a_loader_is_reported() -> None:
    source = '''@route("/x", methods=["POST"])
def x():
    return torch.load(request.files["m"])
'''
    assert _findings(source) == [("x", "torch.load", 3)]


def test_a_value_from_a_call_the_predicate_does_not_know_is_quiet() -> None:
    """Stated limitation, pinned: bytes taken through an unlisted transform are not followed."""
    source = '''@route("/x", methods=["POST"])
def x():
    return pickle.loads(decrypt(request.data))
'''
    assert _findings(source) == []


def test_a_loader_outside_a_handler_is_quiet() -> None:
    source = '''def restore(payload):
    return pickle.loads(payload)
'''
    assert _findings(source) == []


def test_uploaded_data_read_through_a_no_argument_read_is_reported() -> None:
    """A zero-argument call on the uploaded stream is that stream's bytes: read() must not end the flow."""
    source = '''@route("/restore", methods=["POST"])
def restore():
    upload = request.files["f"]
    return pickle.loads(upload.stream.read())
'''
    assert _findings(source) == [("restore", "pickle.loads", 4)]

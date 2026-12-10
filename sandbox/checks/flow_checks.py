#!/usr/bin/python3
"""TOOL-010 request-to-sink flow checks. Runs inside the analyzer sandbox: standard library only, reads /work/src.

One concept per rule id, each a ``route_sink`` concept record: the sources are request data, the sinks are the closed
list the concept names, the sanitisers are the closed list it names, and the flow has to stay inside one function body.
The predicate decides; this file only walks the tree and writes what it decided.

Output: {"results": [{check_id, path, start, end, function}], "scanned": [paths],
"errors": [{type, level, path}]}. Reports locators only, never file content.

A file that does not parse is not read, so it is not counted as scanned, and it is named once, in ``errors``.
``errors`` is the runner's own channel for a non-fatal tool error: an entry the policy allows there becomes a
coverage limitation on the report, which is what a file this check could not read has to be. A check that quietly read
nothing must not look like a check that found nothing.
"""
from __future__ import annotations

import ast
import json
import sys
from pathlib import Path

from authz_role import AuthzConcept, decisions
from csrf_policy import CsrfConcept, exempted_routes
from entry_guard import ArchiveConcept, unguarded_extractions
from exception_leak import ExceptionConcept, leaked_details
from fail_open import FailOpenConcept, open_failures
from file_read import FileReadConcept, unguarded_reads
from object_loader import LoaderConcept, untrusted_loads
from outbound_url import UrlConcept, unguarded_calls
from route_guard import RouteGuardConcept, unguarded_routes
from route_sink import Concept, reach_in_tree
from upload_path import UploadConcept, unguarded_saves

#: Where the sandbox mounts the tree it reads, so a parse error names the path the report's other tools name.
SRC_ROOT = "/work/src"

SKIP_DIRS = {"node_modules", ".git", ".venv", "venv", "site-packages", "build", "dist", "__pycache__", ".tox"}

#: The request properties a source may be read from. The concept names them; the predicate reads only these.
REQUEST_PROPERTIES = frozenset({"args", "form", "json", "data", "values", "files", "headers", "cookies",
                                "GET", "POST", "body", "query", "params"})

CONCEPTS: tuple[Concept, ...] = (
    Concept(
        id="fc.python.shell-command-built-string",
        weakness_id="WK-041",
        sink_calls=frozenset({
            "subprocess.run", "subprocess.call", "subprocess.check_call", "subprocess.check_output",
            "subprocess.Popen", "os.system", "os.popen", "os.execv", "os.execve", "os.spawnv", "commands.getoutput",
        }),
        source_properties=REQUEST_PROPERTIES,
        # A shell argument that went through one of these is quoted for the shell. ``urllib.parse.quote`` is not here:
        # it percent-encodes for a URL and quotes nothing for a shell.
        sanitisers=frozenset({"shlex.quote", "pipes.quote"}),
    ),
    Concept(
        id="fc.python.code-evaluated-from-value",
        weakness_id="WK-042",
        sink_calls=frozenset({"eval", "exec"}),
        source_properties=REQUEST_PROPERTIES,
        # Nothing applied to a string makes eval safe: the fix is to stop evaluating it, which is what the fixed fixture
        # does, so this concept names no sanitiser. ``compile`` is deliberately absent: the predicate matches a bare
        # name, so naming it would report re.compile too.
        sanitisers=frozenset(),
    ),
    Concept(
        id="fc.python.sql-statement-built-strings",
        weakness_id="WK-043",
        sink_calls=frozenset({"cursor.execute", "cursor.executemany"}),
        source_properties=REQUEST_PROPERTIES,
        sanitisers=frozenset(),
        # The statement is the dangerous argument, and a value passed beside it is a bound parameter, which is the safe
        # form for SQL rather than a flow. Dotted sinks only: a bare ``execute`` would match any object that happens to
        # have that method. ``sql`` is the name the statement carries when the caller passes it by keyword, which the
        # position alone cannot see.
        sink_argument=0,
        sink_argument_name="sql",
    ),
    Concept(
        id="fc.python.html-response-unencoded",
        weakness_id="WK-044",
        sink_calls=frozenset({"HttpResponse", "Response", "make_response"}),
        source_properties=REQUEST_PROPERTIES,
        # The escapers that encode a value for HTML text. A value that went through one of these has been encoded for the
        # context it lands in, so it is not a flow; a JSON response is not a sink here, because the value is data there.
        sanitisers=frozenset({"escape", "markupsafe.escape", "html.escape", "clean", "bleach.clean"}),
    ),
)


#: The outbound-URL concepts, answered by their own predicate: a request-derived URL reaching an outbound call, with no
#: host check gating it. The flow predicate cannot express the safe form - a host allow-list is a gate rather than a
#: transform of the value - so the concept is answered at the call, with the gate the upload-path predicate already reads.
URL_CONCEPTS: tuple[UrlConcept, ...] = (
    UrlConcept(
        id="fc.python.request-url-outbound",
        weakness_id="WK-052",
        sink_calls=frozenset({
            "requests.get", "requests.post", "requests.put", "requests.patch", "requests.delete", "requests.head",
            "requests.options", "httpx.get", "httpx.post", "httpx.put", "httpx.patch", "httpx.delete", "httpx.head",
            "httpx.options", "urllib.request.urlopen", "urllib.request.Request", "urlopen", "urlretrieve",
        }),
        source_properties=REQUEST_PROPERTIES,
        # No sanitiser: an allow-list check before the call is a gate, not a value transform, and the gate is read below.
        sanitisers=frozenset(),
        allow_list_hints=("allowed", "allow_list", "allowlist", "whitelist", "white_list", "hosts", "permitted",
                          "domains"),
    ),
)


#: The upload concepts, answered by their own predicate: a save that lands in a served directory under a scriptable
#: extension. Nothing is followed from request data to it, so the flow predicate cannot answer it, and a concept that is
#: not in this tuple never reaches that file.
UPLOAD_CONCEPTS: tuple[UploadConcept, ...] = (
    UploadConcept(
        id="fc.python.upload-served-scriptable-ext",
        weakness_id="WK-046",
        save_calls=frozenset({"open", "save", "save_file", "write_bytes", "write_text", "copyfile", "copy", "copyfileobj"}),
        served_roots=frozenset({"static", "staticfiles", "static_dir", "static_root", "public", "public_html", "www",
                                "wwwroot", "htdocs", "webroot", "web_root", "media", "uploads", "upload_dir",
                                "upload_folder"}),
        scriptable_extensions=frozenset({".php", ".phtml", ".php3", ".php4", ".php5", ".phar", ".py", ".pyc", ".jsp",
                                         ".jspx", ".asp", ".aspx", ".ashx", ".cgi", ".pl", ".sh"}),
        extension_calls=frozenset({"endswith", "rsplit", "splitext", "split", "suffix", "lower"}),
        allow_list_hints=("allowed", "allow_list", "allowlist", "whitelist", "white_list", "extensions", "ext"),
    ),
)


#: The file-read concepts, answered by their own predicate: a read whose path is built from request data with nothing
#: constraining it first. The flow predicate loses that shape as soon as the path passes through a call it does not know,
#: so the concept is answered where the read happens rather than where the request data starts.
FILE_READ_CONCEPTS: tuple[FileReadConcept, ...] = (
    FileReadConcept(
        id="fc.python.request-path-built-filename",
        weakness_id="WK-049",
        read_calls=frozenset({"open", "send_file", "send_from_directory", "FileResponse", "read_text", "read_bytes"}),
        path_argument_name="path",
        path_arguments=(("send_from_directory", 1),),
        path_builders=frozenset({"join", "path.join", "os.path.join", "abspath", "realpath", "normpath", "relpath",
                                 "expanduser", "expandvars", "resolve", "Path", "PurePath", "PurePosixPath", "format",
                                 "replace", "strip", "rstrip", "lstrip", "lower", "upper", "decode", "encode", "str",
                                 "f", "concat", "absolute", "as_posix", "with_name", "with_suffix", "split", "rsplit"}),
        sanitisers=frozenset({"basename", "secure_filename", "safe_join", "filename_only", "quote_filename"}),
        containment_calls=frozenset({"startswith", "is_relative_to", "commonpath", "commonprefix", "relative_to",
                                     "samefile", "startswith_", "within"}),
        allow_list_hints=("allow", "permit", "whitelist", "white_list", "safe", "known", "public", "valid"),
    ),
)


#: The object-loader concepts, answered by their own predicate: request bytes reaching the argument of a loader that
#: rebuilds an object graph. The flow predicate cannot express the safe form - yaml.load with an explicit SafeLoader is the
#: documented safe call and would be reported beside the unsafe one - so the concept is answered at the loader call.
OBJECT_LOADER_CONCEPTS: tuple[LoaderConcept, ...] = (
    LoaderConcept(
        id="fc.python.unsafe-object-loader-untrusted",
        weakness_id="WK-050",
        load_calls=frozenset({"pickle.loads", "pickle.load", "cPickle.loads", "cPickle.load", "marshal.loads",
                              "dill.loads", "cloudpickle.loads", "yaml.load", "yaml.unsafe_load", "jsonpickle.decode",
                              "torch.load", "joblib.load", "pandas.read_pickle"}),
        data_argument_names=("data", "stream", "file", "f", "string", "s", "filename"),
        safe_loaders=frozenset({"SafeLoader", "CSafeLoader", "BaseLoader"}),
        loader_argument="Loader",
        decoders=frozenset({"b64decode", "urlsafe_b64decode", "decodebytes", "standard_b64decode", "decode",
                            "decompress", "frombuffer", "unhexlify", "unquote", "bytes", "bytearray", "BytesIO",
                            "StringIO", "getvalue", "read", "format", "replace", "strip", "encode", "str"}),
    ),
)


#: The authorization concepts, answered by their own predicate: a role or permission from the request deciding a branch
#: that performs a privileged action. The flow predicate's sinks are calls and an authorization decision is usually a
#: comparison, which is not a call, so the concept is answered at the comparison.
AUTHZ_CONCEPTS: tuple[AuthzConcept, ...] = (
    AuthzConcept(
        id="fc.python.authz-from-client-role",
        weakness_id="WK-051",
        action_calls=frozenset({"delete", "remove", "drop", "update", "create", "insert", "execute", "commit",
                                "publish", "approve", "transfer", "grant", "revoke", "save", "write", "set_role",
                                "delete_user", "delete_record", "update_user", "grant_role", "revoke_role"}),
        role_hints=("role", "permission", "perm", "privilege", "admin", "authoriz", "scope", "is_staff", "is_superuser",
                    "staff", "superuser"),
    ),
)


#: The archive concepts, answered by their own predicate. A concept here is about entries an archive supplies, which
#: never appear in the source, so nothing is followed: what is asked is whether a containment check gates the extraction.
ARCHIVE_CONCEPTS: tuple[ArchiveConcept, ...] = (
    ArchiveConcept(
        id="fc.python.archive-extract-entry-paths",
        weakness_id="WK-045",
        sink_calls=frozenset({"extract", "extractall"}),
        listing_calls=frozenset({"namelist", "infolist", "getnames", "getmembers"}),
        all_entries_sinks=frozenset({"extractall"}),
        normalisers=frozenset({"realpath", "os.path.realpath", "abspath", "os.path.abspath", "resolve", "normpath",
                               "os.path.normpath"}),
        containment_checks=frozenset({"commonpath", "os.path.commonpath", "is_relative_to"}),
        archive_classes=frozenset({"ZipFile", "zipfile.ZipFile", "TarFile", "tarfile.TarFile", "tarfile.open"}),
    ),
)


#: The CSRF concepts, answered by their own predicate: a state-changing route exempted from the protection the rest of
#: the application gets. No value flows anywhere, so the flow predicate cannot answer it: the shape is a configuration
#: decision attached to a handler.
CSRF_CONCEPTS: tuple[CsrfConcept, ...] = (
    CsrfConcept(
        id="fc.python.csrf-exempt-route",
        weakness_id="WK-053",
        sink_calls=frozenset({"csrf.exempt", "csrf_exempt", "exempt"}),
        exempt_names=frozenset({"csrf_exempt"}),
        exempt_attributes=frozenset({"exempt"}),
        state_changing_methods=frozenset({"POST", "PUT", "PATCH", "DELETE"}),
        # The decorators that name one method in the decorator itself, as Flask 2's @app.post does. ``get`` is absent on
        # purpose: a GET that changes nothing is not what an exemption costs.
        method_decorators=frozenset({"post", "put", "patch", "delete"}),
        # The three shapes that say the application protects its routes: the Flask-WTF call that switches the extension
        # on, a settings or app-config assignment, and a middleware list naming the CSRF middleware. The concept's claim is
        # a conjunction, and this is its first half, read from the same file as the route.
        protection_calls=frozenset({"CSRFProtect", "flask_wtf.csrf.CSRFProtect"}),
        protection_settings=frozenset({"WTF_CSRF_ENABLED", "CSRF_ENABLED"}),
        middleware_settings=frozenset({"MIDDLEWARE", "MIDDLEWARE_CLASSES"}),
        middleware_names=frozenset({"django.middleware.csrf.CsrfViewMiddleware", "CsrfViewMiddleware"}),
    ),
)


#: The exception concepts, answered by their own predicate: a detail the handler caught, or a traceback it formatted,
#: reaching the response. The flow predicate's sources are request data, and this leak runs the other way, so the concept
#: is answered where the response is built.
EXCEPTION_CONCEPTS: tuple[ExceptionConcept, ...] = (
    ExceptionConcept(
        id="fc.python.exception-detail-to-client",
        weakness_id="WK-047",
        formatter_calls=frozenset({"traceback.format_exc", "traceback.format_exception", "traceback.format_exception_only",
                                   "traceback.format_tb", "traceback.format_stack", "sys.exc_info", "exc_info",
                                   "format_exc"}),
        # The calls that build the body out of their arguments. A value inside one of these is what the client receives;
        # a value passed to anything else, a logger included, is not the response.
        response_calls=frozenset({"jsonify", "Response", "make_response", "HttpResponse", "JsonResponse"}),
        sink_calls=frozenset({"traceback", "jsonify", "Response", "make_response", "HttpResponse", "JsonResponse",
                              "exc_info"}),
    ),
)


#: The fail-open concepts, answered by their own predicate: an authorisation check whose failure branch does not deny and
#: lets the path continue into the work the check protects. Nothing flows to a sink, so the flow predicate cannot answer it.
FAIL_OPEN_CONCEPTS: tuple[FailOpenConcept, ...] = (
    FailOpenConcept(
        id="fc.python.failure-path-fails-open",
        weakness_id="WK-048",
        authz_calls=frozenset({"authorize", "authorise", "check_permission", "check_access", "require_permission",
                               "require_role", "require_auth", "has_permission", "is_authorized", "is_authorised",
                               "can_access", "verify_token", "permission_required", "login_required"}),
        deny_calls=frozenset({"abort", "redirect", "send_error", "forbid", "forbidden", "deny", "raise_for_status"}),
        # The work an authorisation check is there to protect: a change of state, or the answer that carries one.
        action_calls=frozenset({"create", "delete", "remove", "update", "insert", "save", "write", "commit", "transfer",
                                "grant", "revoke", "publish", "approve", "set_role", "delete_user", "delete_record",
                                "update_user", "create_user", "grant_role", "revoke_role"}),
        sink_calls=frozenset({"authorize", "authorise", "check_permission", "check_access", "require_permission",
                              "require_role", "require_auth", "has_permission", "is_authorized", "is_authorised",
                              "can_access", "verify_token", "permission_required", "login_required", "abort", "redirect",
                              "send_error", "forbid", "forbidden", "deny"}),
    ),
)

ROUTE_GUARD_CONCEPTS: tuple[RouteGuardConcept, ...] = (
    RouteGuardConcept(
        id="fc.python.route-without-auth-guard",
        weakness_id="WK-085",
        guard="authentication",
        # The decorators the frameworks in this catalogue ship for it: Flask-Login's login_required, Flask-JWT's and
        # Flask-JWT-Extended's jwt_required and fresh_jwt_required, FastAPI's Depends-based guards spelled as a decorator,
        # Django's login_required and staff_member_required, and the hand-rolled require_login and auth_required that
        # most applications write once and use everywhere.
        auth_decorators=frozenset({"login_required", "auth_required", "authentication_required", "require_login",
                                   "requires_auth", "require_auth", "jwt_required", "fresh_jwt_required",
                                   "token_required", "staff_member_required", "user_passes_test", "authenticated",
                                   "verified_user_required"}),
        # The same guards called at the top of the body, which is how a framework without decorator support writes it.
        auth_calls=frozenset({"login_required", "require_login", "require_auth", "requires_auth", "authenticate",
                              "check_auth", "verify_token", "verify_jwt", "ensure_authenticated", "current_user_or_401"}),
        auth_attributes=frozenset({"is_authenticated", "is_anonymous"}),
        authorization_decorators=frozenset(),
        authorization_calls=frozenset(),
        authorization_attributes=frozenset(),
        method_decorators=frozenset({"post", "put", "patch", "delete"}),
        state_changing_methods=frozenset({"POST", "PUT", "PATCH", "DELETE"}),
        # A write that is meant to be reachable without a session says so in its own name. The list is short on purpose:
        # every entry is a route whose whole job is to serve a caller who is not signed in yet, or one that proves itself
        # another way, and a handler named after one of them is not reported.
        public_names=frozenset({"login", "signin", "sign_in", "logout", "signup", "sign_up", "register", "registration",
                                "reset", "forgot", "verify", "confirm", "webhook", "callback", "health", "public"}),
    ),
    RouteGuardConcept(
        id="fc.python.route-without-authz-check",
        weakness_id="WK-086",
        guard="authorization",
        # Read only to keep the pair disjoint: this concept reports a route that authenticates the caller and stops there.
        auth_decorators=frozenset({"login_required", "auth_required", "authentication_required", "require_login",
                                   "requires_auth", "require_auth", "jwt_required", "fresh_jwt_required",
                                   "token_required", "staff_member_required", "user_passes_test", "authenticated",
                                   "verified_user_required"}),
        auth_calls=frozenset({"login_required", "require_login", "require_auth", "requires_auth", "authenticate",
                              "check_auth", "verify_token", "verify_jwt", "ensure_authenticated",
                              "current_user_or_401"}),
        auth_attributes=frozenset({"is_authenticated", "is_anonymous"}),
        # The guards that ask whether this caller may make this change: a permission, a role, an ownership test.
        authorization_decorators=frozenset({"permission_required", "permissions_required", "require_permission",
                                            "require_role", "role_required", "roles_required", "requires_role",
                                            "requires_permission", "admin_required", "owner_required",
                                            "require_owner", "authorization_required", "authorize", "can_access",
                                            "has_permission", "is_authorized", "permission_classes"}),
        authorization_calls=frozenset({"check_permission", "require_permission", "ensure_permission",
                                       "assert_permission", "has_permission", "check_role", "has_role", "require_role",
                                       "is_authorized", "authorize", "can_access", "check_ownership", "owns",
                                       "is_owner", "ensure_owner"}),
        authorization_attributes=frozenset({"is_admin", "is_staff", "is_superuser", "has_permission", "is_owner"}),
        method_decorators=frozenset({"post", "put", "patch", "delete"}),
        state_changing_methods=frozenset({"POST", "PUT", "PATCH", "DELETE"}),
        public_names=frozenset({"login", "signin", "sign_in", "logout", "signup", "sign_up", "register", "registration",
                                "reset", "forgot", "verify", "confirm", "webhook", "callback", "health", "public"}),
    ),
)


def scan(src: Path, concepts: tuple[Concept, ...] = CONCEPTS,
         archive_concepts: tuple[ArchiveConcept, ...] = ARCHIVE_CONCEPTS,
         upload_concepts: tuple[UploadConcept, ...] = UPLOAD_CONCEPTS,
         file_read_concepts: tuple[FileReadConcept, ...] = FILE_READ_CONCEPTS,
         loader_concepts: tuple[LoaderConcept, ...] = OBJECT_LOADER_CONCEPTS,
         authz_concepts: tuple[AuthzConcept, ...] = AUTHZ_CONCEPTS,
         csrf_concepts: tuple[CsrfConcept, ...] = CSRF_CONCEPTS,
         exception_concepts: tuple[ExceptionConcept, ...] = EXCEPTION_CONCEPTS,
         fail_open_concepts: tuple[FailOpenConcept, ...] = FAIL_OPEN_CONCEPTS,
         route_guard_concepts: tuple[RouteGuardConcept, ...] = ROUTE_GUARD_CONCEPTS,
         url_concepts: tuple[UrlConcept, ...] = URL_CONCEPTS) -> dict:
    """Every flow the concepts claim, over every Python file under ``src``."""
    results: list[dict] = []
    scanned: list[str] = []
    bad: list[str] = []
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src)
        if SKIP_DIRS & set(rel.parts) or path.is_symlink() or not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        # Read before counting: a file this check cannot parse is not a file it read, so it is not scanned, and the
        # report says so through ``errors`` rather than letting it pass as reviewed with nothing in it. Parsed once, and
        # every concept reads that one tree: the concepts are independent, so re-parsing per concept bought nothing.
        try:
            tree = ast.parse(text, filename=rel.as_posix())
        except SyntaxError:
            bad.append(rel.as_posix())
            continue
        scanned.append(rel.as_posix())
        for concept in concepts:
            found = reach_in_tree(tree, concept, filename=rel.as_posix())
            results += [{"check_id": concept.id, "path": rel.as_posix(), "start": r.line, "end": r.line,
                         "function": r.function} for r in found]
        for url_concept in url_concepts:
            calls = unguarded_calls(tree, url_concept, filename=rel.as_posix())
            results += [{"check_id": url_concept.id, "path": rel.as_posix(), "start": r.line, "end": r.line,
                         "function": r.function} for r in calls]
        for upload_concept in upload_concepts:
            saves = unguarded_saves(tree, upload_concept, filename=rel.as_posix())
            results += [{"check_id": upload_concept.id, "path": rel.as_posix(), "start": r.line, "end": r.line,
                         "function": r.function} for r in saves]
        for file_read_concept in file_read_concepts:
            reads = unguarded_reads(tree, file_read_concept, filename=rel.as_posix())
            results += [{"check_id": file_read_concept.id, "path": rel.as_posix(), "start": r.line, "end": r.line,
                         "function": r.function} for r in reads]
        for loader_concept in loader_concepts:
            loads = untrusted_loads(tree, loader_concept, filename=rel.as_posix())
            results += [{"check_id": loader_concept.id, "path": rel.as_posix(), "start": r.line, "end": r.line,
                         "function": r.function} for r in loads]
        for archive_concept in archive_concepts:
            extractions = unguarded_extractions(tree, archive_concept, filename=rel.as_posix())
            results += [{"check_id": archive_concept.id, "path": rel.as_posix(), "start": r.line, "end": r.line,
                         "function": r.function} for r in extractions]
        for authz_concept in authz_concepts:
            decided = decisions(tree, authz_concept, filename=rel.as_posix())
            results += [{"check_id": authz_concept.id, "path": rel.as_posix(), "start": r.line, "end": r.line,
                         "function": r.function} for r in decided]
        for csrf_concept in csrf_concepts:
            exemptions = exempted_routes(tree, csrf_concept, filename=rel.as_posix())
            results += [{"check_id": csrf_concept.id, "path": rel.as_posix(), "start": r.line, "end": r.line,
                         "function": r.function} for r in exemptions]
        for exception_concept in exception_concepts:
            leaks = leaked_details(tree, exception_concept, filename=rel.as_posix())
            results += [{"check_id": exception_concept.id, "path": rel.as_posix(), "start": r.line, "end": r.line,
                         "function": r.function} for r in leaks]
        for fail_open_concept in fail_open_concepts:
            failures = open_failures(tree, fail_open_concept, filename=rel.as_posix())
            results += [{"check_id": fail_open_concept.id, "path": rel.as_posix(), "start": r.line, "end": r.line,
                         "function": r.function} for r in failures]
        for route_guard_concept in route_guard_concepts:
            unguarded = unguarded_routes(tree, route_guard_concept, filename=rel.as_posix())
            results += [{"check_id": route_guard_concept.id, "path": rel.as_posix(), "start": r.line, "end": r.line,
                         "function": r.function} for r in unguarded]
    unread = sorted(set(bad))
    # One record per parse failure, and it is the runner's channel: that entry is what the policy turns into a coverage
    # limitation, so a second list of the same paths beside it was a copy nobody read and could drift.
    return {"results": results, "scanned": sorted(set(scanned)),
            "errors": [{"type": "PartialParsing", "level": "warn", "path": f"{SRC_ROOT}/{rel}"} for rel in unread]}


def main(src: Path, dest: Path) -> int:
    dest.write_text(json.dumps(scan(src), sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]), Path(sys.argv[2])))

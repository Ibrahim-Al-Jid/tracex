# ADR-033: Redaction and model request scope

Status: **accepted** (2026-12-03), Phase 1.4 D7 (NFR-007, TEST-003, TEST-012, TRX-04). Numbered 033: 031 and 032 belong to D5 and D6, which were built in parallel. No migration.

## Context
Blueprint 06 and 08 say that no key, raw prompt or source text may reach a log or a metric, and that a model request holds only what the review is allowed to send. Before this change:

- `configure_logging` (the JSON formatter with redaction) existed and nothing called it. The API ran under uvicorn's own handlers and the worker and the purge command under `logging.basicConfig`, so none of the redaction applied to a running process, and a traceback printed the exception text.
- Redaction knew a few secret shapes and field names. A provider key of any other shape, or a prompt, was not caught if a provider SDK logged it.
- The run-failure log line carried the first 200 characters of a tool's stderr, which can quote the source the tool was reading.
- Metric labels were checked for a few IDs only.
- `model_eligible_file_bytes` (2 MiB) was declared and read by nothing, and no code decided which files a model request may hold. (Since the Phase 1.4 review fixes it is read and enforced; see the correction at the end.)

## Decision
**Logs.** `configure_logging` is called by `tracex.api.main:create`, the worker and the purge command, before anything logs. It also removes uvicorn's own handlers so server records reach the one redacting handler. Redaction has three layers: sensitive field names, known secret shapes (now also Google API keys and GitHub tokens), and exact values. `protect(*values)` declares values that must not appear in any line while a block runs; the line is scrubbed again after serialisation, so an object stringified at the last step is covered, and the JSON-escaped form of a value is covered too. The model gateway protects the key from the moment it reads it and the request's messages while the request is in flight, for `generate` and `verify`, so a provider SDK that logs its own request at debug level cannot write either. Protection is counted, so two requests holding the same value do not release it for each other, and it ends when the block ends, including on an exception. A value shorter than 8 characters is not protected, because scrubbing it would damage unrelated lines. The failure log of a run now carries the exception type and the tool status, not the tool's detail.

**Metrics.** A label name must be a lower-case identifier and may not name private content (secret, token, key, prompt, snippet, source, raw, content, message, file); a label value must be a token of at most 64 letters, digits and `_ . : -`. Free text cannot be a label, so a prompt or a source line cannot be one.

**Model request scope** (`intelligence/models/scope.py`). `plan_model_files` decides from the inventory which files a request may use: the code-sharing setting must be on, the file must be in the set the task asked for, be JavaScript or TypeScript, not generated or vendored, and not larger than `model_eligible_file_bytes`. Every excluded file has one fixed reason. `read_model_file` is the only way to get a `ModelFile`, and it checks again at read time what the plan assumed: the path is in the plan, stays inside the snapshot root, is a regular file and not a symlink, is at most the cap by the bytes actually read (a file that grew after the inventory is refused), still has the digest the snapshot recorded, and is UTF-8. Secret-shaped values in an allowed file are replaced before the text leaves. `build_scoped_request` builds the request from a fixed instruction and the rendered files, with a fence that a file cannot close, and attaches no metadata. A refusal is a `ScopeViolation` whose message is its code.

## Consequences and limits
- (Superseded, see the correction below.) When this ADR was accepted the scope module had no caller.
- No account setting for code sharing exists. `share_code` is an argument, and the caller must supply the real setting. Passing `True` unconditionally would defeat the control.
- File redaction covers known secret shapes. A secret of another shape in an allowed file is sent. The 2 MiB cap and the allowed-file rule are the hard limits.
- The exact-value layer protects values while a block runs in one process. It does not reach a log line written by another process, and it cannot remove text that is only part of a protected value.
- The `ModelFile` repr hides its text, and `Message.content` already hid itself, so an accidental `repr` in a log is safe. An f-string of the text is not, and the scrubber is the net for that.
- Every table (evidence included), the stored report (which status and export read) and the logs were checked with a planted value on a run that has no finding (the tool path needs Semgrep, which the sandbox for this change did not have). The finding-bearing path stores locators and digests only (ADR-025, `test_pipeline_e2e`), and a planted value through a finding is not tested here.

## Correction after the Phase 1.4 review (2026-12-03)
- **The scope module now has a caller.** The D5 context builder (`intelligence/agents/context.py`) plans and reads every file through `plan_files` and `read_model_file`, so code sharing, language, generated or vendored exclusion, the 2 MiB cap, symlink and FIFO refusal and the digest check all apply to the specialist and reviewer requests. `model_eligible_file_bytes` is therefore enforced (it is not in `_unenforced`) and read by the pipeline. *(Amended by ADR-037: scan creation pins the account's ready connection and the worker builds the seam per run, so a scan with a ready connection does send requests, with code sharing off unless the account turned it on.)*
- `read_model_file` opens the file one path component at a time with `O_NOFOLLOW` relative to a directory descriptor, and reads at most cap + 1 bytes, so a huge file is never read whole before the cap check. A link in a directory component is `path_outside_snapshot`; a link as the file itself is `file_unreadable`.
- **One redactor.** `infrastructure/observability/redaction.py` holds the sensitive keys, the secret shapes and the multi-line PEM block pattern. Logging, scope and the context builder all use it. A private key block is replaced as a block (line count kept); an unterminated one stops at a quote or the end of the text. The key `code` is no longer sensitive (it hid `reason_code` and `error_code`).
- **Log paths added:** a `LogRecord` factory scrubs message, arguments and traceback text of every record, including a third-party logger whose handler does not propagate; `sys.excepthook` and `threading.excepthook` print the exception type only.
- `share_code` is still an argument; `SpecialistSeam.share_code` defaults to False, so a seam sends no source unless its builder says so. No account setting stores the choice yet.

## Amendment 2026-12-07: the traceback is kept, scrubbed

Decided by Ibrahim Hamdy on 2026-12-07, delegated (owner 1, from a run that could not be diagnosed).

The correction above left the log with the exception type and no stack. That cost two failures in one CI run: a
RuntimeError on a scan POST and a RuntimeError on a login were logged identically, nothing could be reproduced from
either artifact, and a security product cannot answer an unexplainable 500 on a login with "something went wrong".
The stack is now kept.

The record factory formats the traceback once, on the record, through the same scrubber every message line goes
through: known secret shapes, sensitive field names, and the exact values `protect` declares are removed from it, in
their plain, JSON-escaped and repr forms, and the whole serialised line is scrubbed again at the end. The frames, their
files and line numbers, the exception type and the exception's own text are kept. Nothing else is added to a line: no
request body, no headers, no cookie, no prompt, no source. `sys.excepthook` and `threading.excepthook` still print the
type only, so a crash before logging is configured adds nothing.

The limit is the scrubber's own and it is unchanged by this: a value that matches no known shape and that no caller
declared with `protect` is not caught, in a traceback any more than in a message line. What keeps a key out is the
gateway protecting it and the shapes knowing it, not the absence of a stack.

"""The validation families as data: their names, what each one means, and the note the published file carries.

This module exists so that something can describe the families without importing the adjudication policy. The policy
module (``adjudicate/validation.py``) loads the published table at import, on purpose: the service does not start on a
table it could not read. That makes it the wrong module for a tool whose job is to repair the table - the generator would
die in exactly the state it exists to fix. Nothing here has an import-time load or a side effect, so
``scripts/generate_families.py`` can import it while the tree is stale, missing the file, or both.

The predicates stay in the policy module, because a predicate is logic. What lives here is only the vocabulary: which
families exist and the sentence each one means.
"""

from __future__ import annotations

#: The shape of the published document. Bumped when the document's meaning changes, not when a weakness moves.
DOCUMENT_VERSION = 1

#: What each family means, in the order a reader should meet them. A family named here and nowhere in the policy is a
#: table nobody can apply, so a test holds the two lists equal.
FAMILY_DESCRIPTIONS: dict[str, str] = {
    "rule": "a reviewed rule the weakness record lists produced the observation",
    "advisory": "the package, resolved version and advisory id come from the pinned snapshot match",
    "package_setting": "a reviewed package setting check produced the recorded file and span",
    "iac_setting": "a reviewed infrastructure check produced the recorded file and span",
    "route_observation": "a reviewed route check produced the recorded file and span",
    "redacted_secret": "a reviewed secret rule produced a file and span without a secret payload",
    "none": "no predicates are defined, so a candidate for this weakness can never reach E3",
}

#: The family names, which is what a record may name and what the policy must implement a predicate for.
FAMILY_NAMES: tuple[str, ...] = tuple(FAMILY_DESCRIPTIONS)

#: What the published file says about itself. It is here rather than in the file so a deleted file can be regenerated
#: whole: the generator writes this sentence, and an edit to it in the file is caught by the same check as an edit to the
#: mapping.
NOTE = (
    "Which validation family each weakness is judged by. The weakness record declares it (catalog/weaknesses/<id>.json, "
    "field \"family\"), and this whole file is generated from those records by scripts/generate_families.py; a test "
    "fails when regenerating would change it. The predicates each family runs are code, in "
    "backend/src/tracex/deterministic/adjudicate/validation.py, because a family is a predicate, and a predicate is "
    "logic, not a fact. A weakness with no predicates is recorded as \"none\" rather than left out, so a missing entry "
    "and a deliberate none never look the same."
)

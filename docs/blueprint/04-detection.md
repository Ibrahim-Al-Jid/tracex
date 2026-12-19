# TraceX — Detection

**Design baseline.** Owns how an observation is produced: the catalogue, the tools, the sandbox, the specialists and the
model layer. [Index](README.md).

## One catalogue

The detection knowledge is one folder at the repository root, `catalog/`, and the loader reads it and nothing else. A
check the catalogue does not hold is not a check.

```text
catalog/
  checks/<check id>/     check.json, its rules/, and its fixtures: positive, clean, fixed, near_miss
  tools/                 one definition per engine: id, version, licence, inputs, profile, limits
  weaknesses/            one record per weakness: category, family, CWEs, guidance, limitations
  advisories/            the pinned advisory snapshots and the exploit-signal file
  taxonomies/            CWE, CWE Top 25, OWASP Top 10, OWASP API Top 10, ASVS, each with its source and date
  languages.json         the language vocabulary: extensions, model_visible, analysed
  ecosystems.json        the ecosystems, their lockfiles, their formats and the directories to skip
  families.json          the weakness-to-family table, generated from the weakness records
  licence.json           the licence register, one row per rule or config file
  trivy-concepts.json    the Trivy checks this catalogue recognises
```

The folder is the manifest. A check's record lists its rule files and any config file beside them by digest, and the
folder name is the check id, so a record and its folder cannot disagree. A config file counts because it changes what a
tool reports, so the rule set is read and digested as one set: a file cannot be loaded without being digested, or
digested and never loaded ([ADR-042](../adr/042-a-check-ships-its-own-config.md)). A check ships its own fixtures, and
the four kinds are what a promotion needs.

The registry validates the catalogue at load: a dangling capability, weakness, rule or tool reference, a fixture outside
the check folder, a rule file the record does not list, a language token the vocabulary does not name, a weakness whose
CWE no taxonomy holds - each is an error, and the service does not start. Failing loudly is the design: a catalogue that
loads with a warning is a catalogue nobody reads.

## Tools

The registered engines are each a definition in `catalog/tools/`: Semgrep for source rules, the internal checks for
package and lockfile configuration, OSV-Scanner for resolved dependencies against the pinned advisories, Gitleaks for
credential shapes, Trivy for container and infrastructure configuration, the Dockerfile checks, and the flow checks that
read a route and its handler. A definition names the exact version, the licence, the inputs it accepts, the sandbox
profile it runs under, and its limits.

An adapter runs inside the analyzer sandbox, not in the worker. The tool version installed in the image is the version
the definition names, bound read-only into the sandbox, so a tool is never whatever the host happens to have. A tool
request is validated against the registry, the current authorization and the budget; there is no arbitrary command and no
uploaded scanner configuration. A tool that fails, times out or returns output that cannot be parsed produces a failed
coverage row with its reason, not a silent zero.

## Weaknesses and families

A weakness record is the canonical definition: an id, a name, a category, the CWEs it maps to, the validation family that
judges it, the evidence it requires, its remediation and its limitations. A check points at a weakness; several checks
may cover one weakness in different frameworks, and the weakness stays one record.

The family is the weakness record's field, and `catalog/families.json` is a mirror generated from those records by
`scripts/generate_families.py`. A weakness with no family, or a mirror that disagrees with a record, is an error and the
registry refuses to load; there is no built-in table to fall back to. That is the rule the chapter states, and the
reason it states the rule rather than the mechanism is that the mechanism has already moved once.

## Vocabularies

`catalog/languages.json` names every language and format the product reads, the extensions each one owns, whether a model
request may contain it, and whether the scanner analyses it as source. A token the file does not name does not exist for
the scanner, the registry or the model. `analysed: false` means the language is inventoried and handed to the
deterministic tools but not analysed as source - a JSON file is read by a lockfile reader, not parsed as code.

`catalog/ecosystems.json` does the same for dependencies: the ecosystems, the lockfile names each writes, the format each
is read as, and the directories the reader skips. Adding an ecosystem or a format is a record, not a change in three
modules. A tree whose vocabulary cannot be read does not start, so no built-in list can quietly stand in for it.

## Advisories

Dependency findings come from a pinned snapshot of published advisories, not from a live query. Each ecosystem has its
own snapshot with an export date, a count and a digest, recorded in `catalog/advisories/` and named in the report's
limitations. The snapshot is refreshed by a scheduled job that rebuilds it from the OSV export, verifies it against its
manifest and opens one change carrying the data and its counts; a refresh never rewrites a published report. A clean
dependency result means no match in the snapshot the run used, and the report says which snapshot that was
([ADR-047](../adr/047-a-catalogue-model-may-be-called-without-a-pinned-upstream.md)).

## Planning and applicability

The planner reads the inventory, the registry and the run's scope. A check declares what it applies to - language,
framework, and the paths it needs - and the planner plans it only where that holds. A check that cannot apply is a
coverage row saying why, never a clean result. A missing lockfile skips the dependency work with a reason; a file the
parser could not read stays unknown rather than empty.

Applicability is data on the check record, so the planner has no second list to keep in step. A check that applies to a
framework is planned for that framework's shape only, and its limitation says so.

## The sandbox

Analysis runs in a sandbox with no network, a read-only source tree, bounded scratch space, a wall-clock timeout, and
memory and process limits. The default backend is bubblewrap; a rootless OCI backend (Podman) is available and off by
default, chosen per deployment with `TRACEX_ANALYZER_BACKEND`
([ADR-040](../adr/040-rootless-podman-analyzer-backend.md)). The isolation suite runs the analyzer's own limits as a test
rather than assuming them.

What the design promises is the boundary: no network, no host socket, no credentials, no writable path outside the
scratch directory, and a refused result rather than a truncated one when a limit is hit. What it does not promise is that
every host enforces cgroup memory and pid limits: a host that does not delegate the controllers can ignore them, and the
only hosts this has run on are the CI runner and a development machine running the compose stack.

## The specialists

A profile exists per role, never one per weakness:

| Profile | Owns | Reads | Produces |
|---|---|---|---|
| Source and configuration | `semgrep`, `internal-checks` | the observations of its tools, a bounded source span, the rule and weakness records | contextual candidates with a claim, a locator and limitations |
| Dependency | `osv-scanner` | the resolved inventory and the matching advisory records | an interpretation of the affected version, with no invented reachability |
| Validation reviewer | no tool | one candidate, its family predicates and its original evidence | a reasoned assessment or an abstention; it can never promote a failed deterministic validation |

A profile defines its objective, a versioned prompt, its input and output schema, the retrieval it may use, its limits
and its activation. Handoffs are typed messages through the orchestrator. A malformed output gets one bounded repair
attempt and then abstains, and the deterministic observation survives either way.

Gitleaks and Trivy are owned by no specialist, and that is policy: a secret finding is reported by its rule, its locator
and an excerpt whose secret shapes are masked before the window is cut, and a misconfiguration finding is reported by its
check, its file and the lines the check read. Asking a model to interpret either would put the neighbourhood of a secret,
or a restatement of a deterministic result, into a provider request. An observation from a tool with no owning specialist
is kept, assigned to no agent, and published through the deterministic path.

## The model layer

The account brings its own key. A connection stores a secret reference, never the key, and the gateway reads the secret at
dispatch. The adapters behind one interface are OpenAI, Anthropic, Gemini and OpenRouter, and a connection is
verified before it is usable: the verification calls the provider with no prompt and no code.

A review pins its connection and its model. Code sharing is a per-account choice read at dispatch time rather than once
per review, so turning it off stops source leaving for the remaining tasks of a review already running. The gateway sends
the minimum redacted context, records usage per call, and enforces the run's budget in shared storage so two processes
cannot spend the same call twice.

A provider failure is not a failed review. The gateway returns a marked static fallback, the report keeps the
deterministic findings, and the coverage says which model work did not happen. A missing or undecryptable secret is
definitive and does not fall back; a store outage is retryable. Neither retries inside one dispatch - the retry is the
review's, on the same request id.

## Promotion

A check's state is earned, not declared. `implemented` means the rule runs and is tested; `supported` means the product
advertises it as coverage, and it needs a positive fixture that yields the weakness, a clean fixture that yields nothing,
a fixed fixture that is quiet, a near-miss fixture that is quiet, a stated limitation and a recorded scan under
`docs/records/`. The registry refuses the higher states without them, so the bar binds at load time and not only in a
test.

Coverage is written once, by one writer, per check and per target: a tree scanner writes one row for the snapshot, a
lockfile reader writes one row per lockfile it read and one skipped row naming a lockfile it did not. A check that did
not run is a row with a reason, which is what makes a partial review honest.

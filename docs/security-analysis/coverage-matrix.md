# Tool and capability inventory

The current registry is in `capabilities/`. In addition to Express and npm, it contains a PyPI advisory check
for exact versions, Flask and Django checks for explicit Secure, HttpOnly, debug and CORS settings, and one
credentialed CORS check each for Fastify, NestJS and Koa. These additions are `implemented` and findings based on
them require review. The Python code index uses Python's AST to record symbols, local imports and direct
Flask/Django route and handler links. The rules check literal configuration, with no dynamic settings evaluation.
Each capability describes its inputs, exact limits and positive and clean fixtures. The remaining sections record
the original capability inventory.

Snapshot definitions below are literal source metadata. Registry states reflect the current capability manifests. Presence of a definition is not proof of functional coverage.

## CAP-WK-001-express-session

```json
{
  "id": "CAP-WK-001-express-session",
  "version": "1",
  "weakness_id": "WK-001",
  "languages": [
    "javascript",
    "typescript"
  ],
  "frameworks": [
    "express"
  ],
  "tool_id": "semgrep",
  "tool_version": "1.187.0",
  "rule_pack": "configuration",
  "rule_id": "tracex.wk-001.session-cookie-secure-false",
  "applicability": {
    "requires_languages": [
      "javascript",
      "typescript"
    ],
    "requires_any_file_matching": [
      "*.js",
      "*.mjs",
      "*.cjs",
      "*.jsx",
      "*.ts",
      "*.tsx"
    ],
    "requires_any_dependency": [
      "express-session"
    ]
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "rules/configuration/fixtures/wk-001/positive",
    "clean": "rules/configuration/fixtures/wk-001/clean"
  },
  "limitations": [
    "Only the literal secure: false setting is detected, inside a session(...) options object or in an options object declared in the same file and passed to session(config). Options built in another file or by a function, and the middleware imported under another name, are not detected."
  ]
}
```

## CAP-WK-002-npm-lockfile

```json
{
  "id": "CAP-WK-002-npm-lockfile",
  "weakness_id": "WK-002",
  "languages": [
    "json"
  ],
  "frameworks": [
    "npm"
  ],
  "tool_id": "osv-scanner",
  "rule_pack": "dependency",
  "rule_id": "osv.npm.advisory-match",
  "applicability": {
    "requires_any_file_named": [
      "package-lock.json",
      "npm-shrinkwrap.json",
      "yarn.lock",
      "pnpm-lock.yaml"
    ],
    "when_missing": {
      "state": "skipped",
      "reason": "no supported lockfile found, so the dependency task was skipped"
    }
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "lockfile_path_package_version_advisory_id"
  ],
  "fixtures": {
    "positive": "rules/dependency/fixtures/positive",
    "clean": "rules/dependency/fixtures/clean",
    "no_lockfile": "rules/dependency/fixtures/no-lockfile"
  },
  "version": "1",
  "tool_version": "2.7.1"
}
```

## CAP-WK-003-npm-lifecycle-script

```json
{
  "id": "CAP-WK-003-npm-lifecycle-script",
  "weakness_id": "WK-003",
  "languages": [
    "json"
  ],
  "frameworks": [
    "npm"
  ],
  "tool_id": "internal-checks",
  "rule_pack": "internal-checks",
  "rule_id": "ic.npm.lifecycle-script",
  "applicability": {
    "requires_any_file_named": [
      "package.json"
    ],
    "not_applicable_reason": "no package.json in the snapshot"
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "rules/internal-checks/fixtures/lifecycle-positive",
    "clean": "rules/internal-checks/fixtures/clean"
  },
  "version": "1",
  "tool_version": "2"
}
```

## CAP-WK-003-npm-unpinned-range

```json
{
  "id": "CAP-WK-003-npm-unpinned-range",
  "weakness_id": "WK-003",
  "languages": [
    "json"
  ],
  "frameworks": [
    "npm"
  ],
  "tool_id": "internal-checks",
  "rule_pack": "internal-checks",
  "rule_id": "ic.npm.unpinned-dependency-range",
  "applicability": {
    "requires_any_file_named": [
      "package.json"
    ],
    "not_applicable_reason": "no package.json in the snapshot"
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "rules/internal-checks/fixtures/unpinned-positive",
    "clean": "rules/internal-checks/fixtures/clean"
  },
  "version": "1",
  "tool_version": "2"
}
```

## CAP-WK-014-express-session-httponly

```json
{
  "id": "CAP-WK-014-express-session-httponly",
  "version": "1",
  "weakness_id": "WK-014",
  "languages": [
    "javascript",
    "typescript"
  ],
  "frameworks": [
    "express"
  ],
  "tool_id": "semgrep",
  "tool_version": "1.187.0",
  "rule_pack": "configuration",
  "rule_id": "tracex.wk-014.session-cookie-httponly-false",
  "applicability": {
    "requires_languages": [
      "javascript",
      "typescript"
    ],
    "requires_any_file_matching": [
      "*.js",
      "*.mjs",
      "*.cjs",
      "*.jsx",
      "*.ts",
      "*.tsx"
    ],
    "requires_any_dependency": [
      "express-session"
    ]
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "rules/configuration/fixtures/wk-014/positive",
    "clean": "rules/configuration/fixtures/wk-014/clean"
  },
  "limitations": [
    "Only the literal httpOnly: false setting is detected, inside a session(...) options object or in an options object declared in the same file and passed to session(config). Options built in another file or by a function, and the middleware imported under another name, are not detected."
  ]
}
```

## CAP-WK-015-errorhandler-unconditional

```json
{
  "id": "CAP-WK-015-errorhandler-unconditional",
  "version": "1",
  "weakness_id": "WK-015",
  "languages": [
    "javascript",
    "typescript"
  ],
  "frameworks": [
    "express"
  ],
  "tool_id": "semgrep",
  "tool_version": "1.187.0",
  "rule_pack": "configuration",
  "rule_id": "tracex.wk-015.errorhandler-unconditional",
  "applicability": {
    "requires_languages": [
      "javascript",
      "typescript"
    ],
    "requires_any_file_matching": [
      "*.js",
      "*.mjs",
      "*.cjs",
      "*.jsx",
      "*.ts",
      "*.tsx"
    ],
    "requires_any_dependency": [
      "errorhandler"
    ]
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "rules/configuration/fixtures/wk-015/positive",
    "clean": "rules/configuration/fixtures/wk-015/clean"
  },
  "limitations": [
    "Detection needs errorhandler imported in the same file as the app.use call, with require, a default import or a namespace import (import * as name)."
  ]
}
```

## CAP-WK-016-cors-any-origin-credentials

```json
{
  "id": "CAP-WK-016-cors-any-origin-credentials",
  "version": "1",
  "weakness_id": "WK-016",
  "languages": [
    "javascript",
    "typescript"
  ],
  "frameworks": [
    "express"
  ],
  "tool_id": "semgrep",
  "tool_version": "1.187.0",
  "rule_pack": "configuration",
  "rule_id": "tracex.wk-016.cors-any-origin-with-credentials",
  "applicability": {
    "requires_languages": [
      "javascript",
      "typescript"
    ],
    "requires_any_file_matching": [
      "*.js",
      "*.mjs",
      "*.cjs",
      "*.jsx",
      "*.ts",
      "*.tsx"
    ],
    "requires_any_dependency": [
      "cors"
    ]
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "rules/configuration/fixtures/wk-016/positive",
    "clean": "rules/configuration/fixtures/wk-016/clean"
  },
  "limitations": [
    "Only the literal origin: true with credentials: true is detected, inside one cors(...) call or in an options object declared in the same file and passed to cors(options). Options built elsewhere, in another file or by a function, and compiled output such as (0, cors_1.default)(...) are not detected."
  ]
}
```

## CAP-WK-017-npm-non-registry-dependency

```json
{
  "id": "CAP-WK-017-npm-non-registry-dependency",
  "weakness_id": "WK-017",
  "languages": [
    "json"
  ],
  "frameworks": [
    "npm"
  ],
  "tool_id": "internal-checks",
  "rule_pack": "internal-checks",
  "rule_id": "ic.npm.non-registry-dependency",
  "applicability": {
    "requires_any_file_named": [
      "package.json"
    ],
    "not_applicable_reason": "no package.json in the snapshot"
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "rules/internal-checks/fixtures/wk-017/positive",
    "clean": "rules/internal-checks/fixtures/wk-017/clean"
  },
  "version": "1",
  "tool_version": "2",
  "limitations": [
    "Only package.json dependency specs are read; a lockfile that resolves a registry name to a git source is not."
  ]
}
```

## CAP-WK-018-npm-insecure-lockfile-source

```json
{
  "id": "CAP-WK-018-npm-insecure-lockfile-source",
  "weakness_id": "WK-018",
  "languages": [
    "json"
  ],
  "frameworks": [
    "npm"
  ],
  "tool_id": "internal-checks",
  "rule_pack": "internal-checks",
  "rule_id": "ic.npm.insecure-lockfile-source",
  "applicability": {
    "requires_any_file_named": [
      "package-lock.json",
      "npm-shrinkwrap.json",
      "yarn.lock",
      "pnpm-lock.yaml"
    ],
    "not_applicable_reason": "no lockfile in the snapshot"
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "rules/internal-checks/fixtures/wk-018/positive",
    "clean": "rules/internal-checks/fixtures/wk-018/clean"
  },
  "version": "1",
  "tool_version": "2",
  "limitations": [
    "Reads resolved and tarball fields line by line; it does not parse the lockfile, so a source URL built another way is not seen."
  ]
}
```

## CAP-WK-019-npm-insecure-npmrc

```json
{
  "id": "CAP-WK-019-npm-insecure-npmrc",
  "weakness_id": "WK-019",
  "languages": [
    "json"
  ],
  "frameworks": [
    "npm"
  ],
  "tool_id": "internal-checks",
  "rule_pack": "internal-checks",
  "rule_id": "ic.npm.insecure-npmrc",
  "applicability": {
    "requires_any_file_named": [
      ".npmrc"
    ],
    "not_applicable_reason": "no .npmrc in the snapshot"
  },
  "support_state": "implemented",
  "evidence_requirements": [
    "file_and_line_locator"
  ],
  "fixtures": {
    "positive": "rules/internal-checks/fixtures/wk-019/positive",
    "clean": "rules/internal-checks/fixtures/wk-019/clean"
  },
  "version": "1",
  "tool_version": "2",
  "limitations": [
    "Only .npmrc files inside the snapshot are read, not user or global npm configuration. Credentials in .npmrc are not reported here (secret findings are Phase 6 work under X1, ADR-025)."
  ]
}
```

## internal-checks

```json
{
  "id": "internal-checks",
  "name": "TraceX internal reviewed checks (TOOL-003)",
  "version": "2",
  "license": "TraceX-authored",
  "profile": "static-offline",
  "argv": [
    "/usr/bin/python3",
    "/work/checks/internal_checks.py",
    "/work/src",
    "/work/out/internal-checks.json"
  ],
  "ok_exit_codes": [
    0
  ],
  "output_file": "internal-checks.json",
  "extra_ro_binds": [
    [
      "analyzer-runtime/checks/internal_checks.py",
      "/work/checks/internal_checks.py"
    ]
  ],
  "rule_pack": "internal-checks",
  "builtin_rules": {
    "ic.npm.lifecycle-script": "WK-003",
    "ic.npm.unpinned-dependency-range": "WK-003",
    "ic.npm.non-registry-dependency": "WK-017",
    "ic.npm.insecure-lockfile-source": "WK-018",
    "ic.npm.insecure-npmrc": "WK-019"
  },
  "notes": "Deterministic, standard-library-only reads of package.json, lockfiles and .npmrc. Never executes anything from the scanned source. Version 2 adds three checks (WK-017, WK-018, WK-019)."
}
```

## osv-scanner

```json
{
  "id": "osv-scanner",
  "name": "OSV-Scanner (offline lockfile matching)",
  "version": "2.7.1",
  "license": "Apache-2.0",
  "profile": "static-offline",
  "argv": [
    "{tool_root}/bin/osv-scanner",
    "scan",
    "source",
    "--offline",
    "--format",
    "json",
    "--all-packages",
    "--output-file",
    "/work/out/osv.json",
    "--verbosity",
    "error",
    "-r",
    "/work/src"
  ],
  "ok_exit_codes": [
    0,
    1
  ],
  "output_file": "osv.json",
  "fixed_env": {
    "OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY": "/work/db"
  },
  "extra_ro_binds": [
    [
      "knowledge/advisories/osv-snapshot",
      "/work/db"
    ]
  ],
  "rule_pack": "dependency",
  "builtin_rules": {
    "osv.npm.advisory-match": "WK-002"
  },
  "accepted_lockfiles": [
    "package-lock.json",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "pnpm-lock.yaml"
  ],
  "notes": "--offline reads only the pinned advisory snapshot bound at /work/db and sends nothing anywhere (verified on osv-scanner 2.7.1 inside a network-less namespace). Exit 1 means vulnerabilities were found. A snapshot with no supported lockfile is skipped by the dispatcher before the tool runs."
}
```

## semgrep

```json
{
  "id": "semgrep",
  "name": "Semgrep Community Edition",
  "version": "1.187.0",
  "license": "LGPL-2.1 (engine); rules in this repository are TraceX-authored",
  "profile": "static-offline",
  "argv": [
    "{tool_root}/bin/semgrep",
    "scan",
    "--config",
    "/work/rules",
    "--json",
    "--output",
    "/work/out/semgrep.json",
    "--metrics=off",
    "--disable-version-check",
    "--no-git-ignore",
    "--disable-nosem",
    "--timeout",
    "20",
    "{targets}"
  ],
  "ok_exit_codes": [
    0,
    1
  ],
  "output_file": "semgrep.json",
  "notes": "Registry configs, uploaded configs and network are impossible: only /work/rules is read and the sandbox has no network. Targets are named file by file, so a .semgrepignore, .gitignore or the scanner's default ignore list inside the uploaded repository cannot hide a file. --disable-nosem keeps in-source nosemgrep comments from suppressing findings.",
  "target_mode": "explicit_files"
}
```

# OSV snapshots for Go, crates.io and Maven, and the fixtures they prove

Phase 5, step 2.3. Run on 10 December 2026 from the branch that adds the three ecosystems.

## What was built

`python scripts/advisory_snapshot.py build --ecosystem Go --ecosystem crates.io --ecosystem Maven` was run on this
machine, with network, as the script's contract requires. Each ecosystem keeps the reviewed advisories of its own
export and nothing else, and what counts as reviewed is per ecosystem: GHSA ids everywhere, PYSEC on PyPI, the Go
vulnerability database's `GO-` records on Go, and RustSec's `RUSTSEC-` records on crates.io. Keeping only GHSA would
have dropped most of Go's and Rust's advisories, which is the reason the selector now takes a prefix list per
ecosystem instead of a single one.

`python scripts/advisory_snapshot.py` (the offline `verify` pass) then reported:

| Ecosystem | Records | Packages | Newest record | ZIP SHA-256 |
| --- | --- | --- | --- | --- |
| npm | 7855 | 3779 | 2026-12-05 | `144c6736e70fa0bf356a1abc0df9bb51c271c5cb7b181d4a2a0c234da0d55305` |
| PyPI | 14419 | 1727 | 2026-12-07 | `10f95ac8b540da9aa933c07874f54d5da08f4dfee604950c983d58a34e5084ef` |
| Go | 9938 | 1668 | 2026-12-10 | `66693a3cd388bab8f107e820627b95cf5f1616d97d4ab8f139f5f13714ccc9d6` |
| crates.io | 3149 | 1739 | 2026-12-10 | `4a63ce4f3da2cd14871a4525e65ed485a3016ed3ba739a149a887f839e276f42` |
| Maven | 7194 | 3316 | 2026-12-09 | `98846ba62d016b3977bb9731a2aeaaffb0442e9e934f212bdd4e49501ba02f4a` |

## What the fixtures do against the real binary

OSV-Scanner 2.7.1, the version the worker image pins, downloaded and checked against the Dockerfile's
`sha256:fb7dab19a8bd9bbe5c3189f09d4b7ee1820c9553a23bac202648a56efd2f6ee8` before use. Each fixture was scanned with the
scanner's own invocation:

```
OSV_SCANNER_LOCAL_DB_CACHE_DIRECTORY=catalog/advisories/osv-snapshot \
  osv-scanner scan source --offline --config /dev/null --format json --all-packages --no-resolve <target>
```

| Capability | Target | Positive tree | Clean tree |
| --- | --- | --- | --- |
| `CAP-WK-002-cargo-lockfile` | `Cargo.lock` | `smallvec 0.6.3`: RUSTSEC-2018-0018, RUSTSEC-2019-0012, RUSTSEC-2021-0003 | none |
| `CAP-WK-002-maven-pom` | `pom.xml` | `com.google.guava:guava 32.0.0`: GHSA-5mg8-w23w-74h3, GHSA-7g45-4rm6-3mm3, GHSA-xxph-c9ww-hj94 | none |
| `CAP-WK-002-go-mod` | `go.mod` | `github.com/dgrijalva/jwt-go 3.2.0+incompatible`: GO-2020-0017 | none |

## The correction this run produced

The first version of the Go capability was keyed on `go.sum`, on the assumption that it is the Go lockfile and
therefore the scanner's target. It is not: scanned directly, the binary reports `No package sources found` and exits
128, which is not one of the tool's accepted exit codes, so a Go tree would have failed the whole scan rather than
matched anything. Scanned at `go.mod`, the same tree reports `GO-2020-0017` for the vulnerable module, with the
versions read from the `go.sum` beside it. The capability therefore requires `go.mod`, and `go.sum` is out of the
scanner's accepted targets for the same reason.

# The pinned OSV snapshot carries five exports (10 December 2026)

<!-- docs-paths: historical -->

This was a section of the gap ledger, moved out of it on 2 January 2027 and unchanged, so that
[docs/gaps.md](../../gaps.md) carries only what is open. Its paths, counts and dates are as they were when it was
written.

Step 1.5 asks for seven ecosystems under the dependency concept. The snapshot in the tree answers for all seven: five OSV
exports carry the package data, and the two npm-compatible formats resolve to npm package names.

What the snapshot holds, with paths so the reading can be checked without re-deriving it:

- `catalog/advisories/osv-snapshot/SNAPSHOT.json` for npm, `SNAPSHOT-PyPI.json`, `SNAPSHOT-Go.json`,
  `SNAPSHOT-Maven.json` and `SNAPSHOT-crates.io.json`.
- `catalog/advisories/osv-snapshot/osv-scalibr/{npm,PyPI,Go,Maven,crates.io}/all.zip`, one directory per export, so the
  tool binds the same five ecosystems the snapshot files carry.
- Each export's `package_count`, `record_count`, export last-modified date and byte size are generated from the files in
  [tree-facts.md](../../tree-facts.md), with the capability that reads each one, so this page does not restate a count that
  drifts.

`catalog/ecosystems.json` names seven: npm, yarn, pnpm, pypi, go, cargo and maven. Yarn and pnpm resolve to npm package
names and are proved by the npm export; PyPI, Go, Maven and crates.io each have their own.

The three capabilities that read the newer ecosystems are in the catalogue and `implemented`, not `supported`:
`CAP-WK-002-go-mod`, `CAP-WK-002-cargo-lockfile` and `CAP-WK-002-maven-pom`. Each carries a positive, a clean and a
`no_lockfile` fixture, and each limitation names the export it matches against offline. What they do not carry is the
`fixed` and `near_miss` trees and the recorded scan that `docs/blueprint/04-detection.md` asks for before a check is
promoted, so none of them can back a validated finding yet. The npm capability sits at the same `implemented` state with
the same three fixture kinds, so this is the ladder rather than a gap peculiar to the three. What remains of 1.5 is that
fixture and scan-record work, not data acquisition.

The readers are in `backend/src/tracex/modules/dependencies/lockfiles.py`. Go takes `go.mod` as the package source and the
versions from the `go.sum` beside it; cargo reads the `[[package]]` blocks `Cargo.lock` resolves, so a requirement in
`Cargo.toml` is not the question; maven reads `pom.xml`'s `dependency` blocks including `dependencyManagement`, and a pom
dependency that states no version resolves to no pin. A parser with the data behind it is still not proven coverage until
the fixtures and the scan record are there.

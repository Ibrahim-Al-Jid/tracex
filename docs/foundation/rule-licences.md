# Rule licences

Every rule or config file a check folder owns has a row in `catalog/licence.json`, keyed by the file's path in the
repository. The row says where the rule came from, what licence it arrives under, which family that licence belongs to,
whether the text was edited, whether it ships to users, the exact attribution the licence requires, and who read it and
when.

The registry refuses three things, and the three are the point of the file:

- a rule file with no row, so a rule cannot arrive without its licence being read;
- a row whose `licence` is `unknown` while `ships` is true, so nothing ships on a licence nobody identified;
- a row whose `family` is `copyleft` while `ships` is true, so the catalogue that goes to users carries no copyleft rule.

It also refuses a row for a file that is not a rule file in the tree, and a row whose family is not one of `permissive`,
`weak_copyleft`, `copyleft`, `public_domain`, `unknown` or `first_party`.

`first_party` is the family for the rules this project writes. There is no third-party licence to read and no
attribution to carry, and calling such a rule `permissive` would describe terms nobody granted. All eighteen rule and
config files in the tree today are first-party, so the report carries no rule attribution line yet; the line appears the
moment a rule from somewhere else is registered.

## The data line the report carries

The line is derived from the family, not written by hand (`tracex.deterministic.licence.data_line`):

| Family | Line |
| --- | --- |
| permissive | `Rules from <source>, <licence>.` with the row's `notice` appended when it has one, which is how Apache-2.0's NOTICE text arrives |
| weak_copyleft | `Rules from <source>, <licence>; the rule text is unmodified.` or `... the rule text is modified.` |
| public_domain | `Rules from <source>, public domain.` |
| first_party, copyleft, unknown | no line: ours carries no obligation, copyleft does not ship, and unknown is refused before it can |

The tool licences, the dependency allowlist and the advisory-snapshot terms are separate decisions and live in
`configs/licence-policy.json` and `docs/foundation/licence-decisions.md`; this register covers rule files only.

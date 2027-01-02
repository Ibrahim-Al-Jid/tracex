# The access policy specialist (P6.3), and what it waits on (23 December 2026)

Phase 3's P6 row is "an internal policy, verified cross-artifact links, an access-policy specialist". The policy is
P6.1 and the links are P6.2, both other owners' items. This record covers P6.3: the fourth specialist profile, written
as data under the rules ADR-031 sets for every profile.

## What is here

`backend/src/tracex/agents/profiles/policy_reviewer/` holds `profile.json` and `prompt.md` for **AGT-004**, the access
policy specialist. Its prompt is pinned by hash (`75d3de9b…`), so editing the prompt without updating the profile is
refused at load time like every other profile.

It is a reviewer, not a candidate producer: `may_propose_candidates` is false, `max_candidates` and
`max_interpretations` are 0, and it owns no tool. It answers `reviewer-output-1`: a verdict of supports, contradicts or
uncertain, an assessment of each predicate the statement is shown with, a rationale and its limitations. It declares
one read, `evidence_lookup`, the read its context builder assembles for it; a test holds that it declares that read and
no other, and that a context built for it carries its observations and their refs. Nothing the loader allows writes,
reaches the network or runs project code.

What it is for: one declared statement at a time, either a statement from the project's own access policy or a declared
link between two of its artifacts, assessed against the evidence the application shows it. The prompt forbids the three
things this role could do harm with: widening the statement, inventing a reference or a digest, and pronouncing a
project compliant, secure or safe. A link is compared on its two recorded digests and its recorded state and nothing
else, and a predicate with no evidence shown for it is `unknown` rather than passed.

## What it was waiting on

Three things were missing on 23 December, and none of them was in this item's files. All three have since landed; the
addendum at the end of this record says when and where.

1. **P6.1's policy contract (Rana's).** Migration 0046 widened `assets.kind` and `artifacts.kind` to allow `policy`, but
   a widened vocabulary is not a contract: nothing ingests a policy document, nothing reads one, and no observation
   kind comes from one. There is no evidence for AGT-004 to be assigned about a policy.
2. **P6.2's route.** The schema landed at `c8eda91` (`artifact_links`, its states and the reason rule, with ADR-057
   settling that a refused link is a 422 and not a coverage row). No route stores a link, re-verifies one or refuses
   one: in this tree `artifact_links` is named only by the migration, the schema module, the project purge and the ADR.
   So no link exists to review either.
3. **The lead routes by tool owner.** `plan_tasks` hands each observation to the specialist that owns the tool which
   produced it (`backend/src/tracex/agents/lead.py`, `owner_of_tool`). A profile that owns no tool is never handed
   anything. Giving AGT-004 work needs a decision about what its observations are and a change to `plan_tasks` and to
   the activation vocabulary in `backend/src/tracex/agents/profiles.py` - shared files, and a different item.

Until those land the profile is reviewed data that loads and validates, and nothing more. This record does not claim
that it runs, that a model is shown a policy or a link, or that any coverage row comes from it.

## What holds it

`backend/tests/test_p63_policy_profile.py` checks that the profile loads under the loader's own rules, that its prompt
is the one its hash pins, that it proposes nothing and owns no tool, that its reads are on the allowlist, that its
answer parses as the reviewer contract, and that adding it changes no plan for the specialists that were already
there. The reviewed-set assertion in `backend/tests/test_d5_specialists.py` now names the fourth profile, and says why
it takes no tool from anyone.

## When the dependencies land

The next step is an observation for a policy statement or a stored link, and a lead route that assigns it. The prompt
and the reads are already pinned here, so that step does not have to change the words the model is given.

## Addendum (2 January 2027): the three dependencies landed

This record was written in the present tense on 23 December and three of its statements were true that day and are not
true now. The code, not this page, is the authority; the three, with the commit that landed each:

1. **A policy is ingested.** `backend/src/tracex/modules/intake/policies.py` (25 December, `149a6091`) and
   `backend/src/tracex/api/routes/policies.py` (26 December, `bc56d3a9`) store a policy document as an artifact and
   produce the observations a declared policy statement is assessed from, and `PoliciesPanel.tsx` is the screen that
   declares one.
2. **A route stores and refuses a link.** `backend/src/tracex/api/routes/links.py` and
   `backend/src/tracex/modules/intake/links.py` (26 December, `bc56d3a9`) store a link, re-verify it and refuse one with
   ADR-057's 422, and `ArtifactLinks.tsx` is the screen that declares one.
3. **The lead hands a declaration to AGT-004.** `backend/src/tracex/agents/lead.py` names `DECLARED_KINDS` and
   `plan_declared`, which give the policy specialist one task per declaration on an allocation of its own, and
   `backend/tests/test_p63_declared_dispatch.py` (26 December, `18990529`) walks the stage over a plan that carries
   declared work only.

So the profile is no longer reviewed data that loads and validates and nothing more: it is planned and dispatched by
kind. What this addendum still does not claim is a live model run of AGT-004. No recorded review has shown a model a
policy or a link and kept the answer, so the specialist's dispatch is proved by a test over a plan rather than by a
run, and the P6 row of [07-delivery](../blueprint/07-delivery.md) is where that state is recorded.

# Evidence-grounded evaluation

A finding about a person is worth nothing if nobody can check it. So a finding exists here only if it points to words that
are really in the résumé, and code, not the model, decides whether they are.

```mermaid
flowchart TB
  R["Résumé text, stored unchanged"] --> M1["Copy with protected details masked"]
  M1 --> E["Model proposes quotes per requirement"]
  E --> V{"Found in the stored text?"}
  V -- no --> U["Kept for audit as unverified,<br/>never used"]
  V -- yes --> O["Evidence row with start and end offsets"]
  O --> J["Model proposes one state per requirement<br/>name, contacts and protected details masked"]
  R --> M2["Second copy, masked further"] --> J
  J --> C["Contracts in code"]
  C --> N{"Negative on<br/>a must-have?"}
  N -- yes --> S["Independent second reading<br/>must also quote"] --> L
  N -- no --> L["Eligibility rules, then a group"]
  L --> H["Recruiter decides"]
```

## Extraction and verification

1. The model gets the whole résumé and the confirmed requirements, and returns quotes, each tied to a requirement.
2. [`locate_span`](../apps/api/src/recruiter_ai/intelligence/segmentation.py) looks for each quote in the stored text: exactly
   first, then ignoring differences in white space. Case must match. There is no fuzzy matching.
3. A match is stored with its start and end positions, so `text[start:end]` gives back the quoted words. Anything else is
   stored with `verified = false`, for audit, and cannot support a finding.

A quote of a masked detail cannot be found in the original, so masking cannot be undone through evidence.

**What this does not prove.** Verification shows that the words are there. It does not show that they support the
requirement. That is a judgment, it can be wrong, and it is what the [evaluation](EVALUATION.md) measures.

![A candidate's page: each requirement with the words that support it](screenshots/candidate.png)

## Judging a requirement

The model returns exactly one state for each requirement:

| State | Meaning |
|---|---|
| `supported` | The words show it |
| `partially_supported` | They show part of it |
| `adjacent` | Related, but not the thing asked for |
| `unknown` | The source doesn't settle it |
| `not_assessable` | The source can't settle it |
| `absent` | The source shows they don't have it |
| `contradicted` | The source says the opposite |

[Contracts](../apps/api/src/recruiter_ai/intelligence/judgment_contracts.py) then decide what may be stored:

- A state needs verified evidence behind it. Citations of unverified quotes are removed.
- **Silence is never a "no".** `absent` and `contradicted` need a verified quote that denies the requirement in words.
  Without one the state becomes `unknown`. (For a constraint such as a location, a different place is enough.)
- Self-praise ("expert in SQL") does not count as having done it.
- "4+ years" is worked out by code from the job dates, not estimated by the model.
- A negative on a must-have goes to a [second reading](../apps/api/src/recruiter_ai/intelligence/second_opinion.py) that is
  not told the first verdict. Unless it agrees and quotes text that can be found, the finding is softened.

## Handling the unknown

A missing requirement that stays `unknown` keeps the person in play. It becomes one drafted question for a recruiter to
approve, or an item for the recruiter to judge. It never becomes a rejection.

## Why there is no total score

A single number lets a strong nice-to-have cover for a missing must-have, and it cannot be checked: nobody can say which
words made it 74. Here, requirements are judged one by one and rules sort people into groups
([DECISION_MODEL.md](DECISION_MODEL.md)). Preferred requirements can strengthen a case and never rescue one.

## Protected characteristics

[`fairness.py`](../apps/api/src/recruiter_ai/intelligence/fairness.py) masks labelled details such as age, date of birth,
gender, marital status, religion, caste, nationality, disability and family names, and titles such as "Mrs", before
the extracting model reads the résumé. The judging model also doesn't see the name, email or phone. Requirements that
encode a protected characteristic ("young", "native speaker") are flagged. The chat declines questions about them.

This is pattern matching, not a guarantee. A characteristic can still be inferred from a school, a club or a gap in dates,
and no bias audit has been done.

## Why the whole résumé, and not top-k retrieval

The first design embedded résumé chunks and gave the model the closest ones. When a relevant section was not among them, the
model saw nothing and reported nothing, which looks the same as missing experience. A résumé fits in one prompt, so the
extractor now reads all of it.

What remains is grounding on the source document with verified quotes. The chunk index and hybrid search are still in the
code with tests, for searching across many people, but **no screen uses them yet**. The cross-role search that does exist
uses PostgreSQL full-text search with terms the model proposes, then an exact word match in code.

## Interview evidence

If a recruiter adds a transcript and confirms consent, the candidate's own words can also be evidence. The same rules hold,
with two more: an interviewer's line is never the candidate's evidence, and confidence, fluency or "I think I could" support
nothing. If the résumé and the interview disagree, both quotes are shown and a person decides.

## The recruiter's authority

The model's read is a proposal. The recruiter's decision is stored beside it with a reason, the read is not rewritten, and
a later read never replaces a recruiter's decision.

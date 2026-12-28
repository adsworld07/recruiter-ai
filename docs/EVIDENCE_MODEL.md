# Evidence Model — Recruiter AI

Evidence is first-class. Claims without provenance are not stored as evidence.

## Record

```text
CandidateEvidence
  id
  organization_id
  candidate_application_id
  requirement_id          # nullable if observation not yet bound
  source_type             # resume | screening | conversation | interview | interviewer | ats | recruiter | web
  source_id
  source_locator          # section, page, char offsets when available
  verbatim_text           # required for resume/screening/transcript quotes
  state
  relevance               # to the bound requirement
  function_relevance      # optional, when judging function
  extractor_confidence    # internal; not a UI percentage
  extraction_version
  verifier_version
  verified                # deterministic
  twin_run_id
  created_at
```

Append-only. Re-extraction under a new version inserts new rows. Judgments pin evidence ids.

## States

| State | Meaning |
|---|---|
| `supported` | Verbatim (or equivalently verified) source actually supports the requirement |
| `partially_supported` | Some but not all of what the requirement needs |
| `adjacent` | Impressive or related, **not** the required thing |
| `unknown` | Looked; could not determine |
| `absent` | Source is the kind that should contain this; it does not |
| `contradicted` | Source conflicts with the requirement or with other evidence |
| `not_assessable` | Source cannot support a judgment (unreadable, wrong language, missing section the Twin will not invent) |

**No evidence ≠ evidence of failure.**  
**Absent** is only used when the Twin has a legitimate expectation that this source would show the thing if it were true (e.g. a must-have skill claimed nowhere in a detailed backend resume). When unsure, use `unknown` or `not_assessable`.

**Evidence of something impressive ≠ evidence of the required thing.** Adjacent stays adjacent.

## Extraction vs verification

1. LLM proposes spans and a candidate state, bound to `requirement_id`.
2. Deterministic verifier checks the span occurs in the source (normalized whitespace). Fail → evidence is not `verified`; it cannot support `supported`.
3. Unverified spans may be logged on the TwinRun as rejected proposals. They do not enter RequirementJudgment `evidence_ids` as support.

The Twin must never fabricate verbatim_text.

## Interview evidence (G1, D68 / D75 / D76 / D77)

Two `source_type`s come from an interview, both stored with `evidence_type = "interview"` and `extraction_version = "iv-v1"`:

- **`interview`**: the candidate's own words in a transcript. Read only under D37: a recruiter asked, named the candidate's speaker and confirmed consent. Each quote is re-verified verbatim against that speaker's turns only (`intelligence.interview_evidence.from_brief`); an interviewer's line is never the candidate's evidence. A brief whose transcript changed since it was read (`text_hash`) is not used.
- **`interviewer`**: an interviewer's written note beside a rating (`from_feedback`). It is labelled as a person's view. A rating with no note counts for nothing; ratings are never averaged and never a score (D75 default).

A quote must say what was done (an act, in the past, in first person, or for a note, what the candidate did) to count: `has_content`. Confidence, fluency, tone, hedges ("I think I could"), self-ratings ("I'm an expert") and wishes support nothing. The transcript text is masked (`mask_for_judgment`) before any model sees it.

What a verified interview quote may do to a requirement is decided by code, not the model (see DECISION_MODEL.md, "Sources of evidence and re-judgment"): raise on content; contradict only on the candidate's own verbatim denial; when the resume and the interview disagree, record both as `sources_disagree` contradictions and leave the state `unknown` for a recruiter. Rejected proposals and their reasons are kept on the TwinRun.

## Function evidence

Function/profession is judged from responsibilities, trajectory, and evidence — not title regex alone. If function cannot be determined: hold / investigate, **never assume compatible**.

Industry match is not function match. Record that distinction explicitly when the Twin sees it.

## Semantic retrieval

pgvector may retrieve resume chunks or similar past evidence. Retrieval hits are **context**, not eligibility. A cosine score is never stored as CandidateEvidence.state.

## Roll-up to a requirement

A RequirementJudgment aggregates evidence for one requirement:

- any verified `contradicted` → requirement state `contradicted` (does not auto-ineligible until Decision/eligibility policy)
- else any verified `supported` with no contradiction → `supported` or `partially_supported` per schema
- else only `adjacent` → `adjacent`
- else `unknown` / `absent` / `not_assessable` as appropriate

Roll-up is deterministic given evidence rows. The LLM does not get a second vote that overrides verified contradiction.

## Recruiter display

Default: one line per requirement (“Node.js — supported”) + why. Expand: verbatim quotes and source, each quote named: “From the resume”, “From their answer”, “From the interview”, “Interviewer's note”. Where the sources disagree the row says “Sources disagree” and shows both; it never picks one. A must-have the interview discussed without showing says “Discussed in the interview, not shown” and holds nothing against the candidate. Never show extractor confidence as a fake-precise percentage.

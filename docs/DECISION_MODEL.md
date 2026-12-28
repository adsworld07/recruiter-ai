# Decision Model — Recruiter AI

> The original design, written before the code. Names and scope have moved on ("slice 1" was the first version built).
> Where this page and the code differ, the code is right. Start with [ARCHITECTURE.md](ARCHITECTURE.md).

Judgment is requirement-level. Ranking is a later consequence. No single 0–100 score is the control plane.

## Pipeline (non-compensatory)

```text
Hiring intent (versioned)
  → Requirements (versioned)
  → Evidence
  → Requirement judgments
  → Function compatibility
  → Eligibility gate          # deterministic
  → Fit assessment            # only if eligible or still unknown
  → Confidence (epistemic)
  → Next action (constrained)
  → Decision record
```

## Eligibility gate (deterministic)

Inputs: requirement judgments + function judgment + importance.

```text
If function is incompatible with high confidence:
    ineligible

If function is unknown:
    not_assessable / hold  (do not fail open)

If any must_have is contradicted:
    ineligible

If any must_have is absent (and policy treats absent as fail for that type):
    ineligible
    # Default slice 1: absent must-have skill/function → ineligible
    # absent nice-to-have → ignore

If any must_have is unknown or not_assessable:
    eligibility pending — investigate if the candidate is otherwise promising
    do not mark ineligible

Preferred / nice-to-have never rescue a must-have failure.
Semantic similarity never rescues a must-have failure.
Education, location, brand, “builder” energy never rescue wrong function.
```

## Lanes (display and later ranking)

What `ShortlistingAgent.resolve_lane` does today (corrected for G9 / D70; the table that stood here before numbered the lanes differently from the code):

| Lane | Code meaning | Recruiter sees |
|---|---|---|
| 1 | Eligible: every must-have shown (`promising` / `progress`) | Recommended |
| 2 | Pending on unknown must-haves a question could settle (`needs_investigation`) | Needs a question |
| 3 | Ineligible: a must-have contradicted or absent on verified evidence (`not_relevant`) | Not a match |
| 4 | A person decides (`recruiter_review`): no must-haves, function only, function differs, screening answered but still open, or **the resume and the interview disagree** on a must-have (G1, D77) | Needs you |
| 5 | Not assessable (`hold`) | Still open (D95; "On hold" is only the recruiter's decision) |

Within a lane, later ranking may use fit synthesis. Lane 3 or 4 must not outrank lane 1 because of a compensatory total.

## Sources of evidence and re-judgment

A requirement judgment can rest on four sources. Each piece of evidence carries `source_type`, and the recruiter sees it named:

| `source_type` | Shown as | Whose words |
|---|---|---|
| resume | From the resume | the candidate's |
| screening answer | From their answer | the candidate's |
| `interview` | From the interview | the candidate's, from a transcript read under D37 |
| `interviewer` | Interviewer's note | the interviewer's: a person's view of the candidate |

Re-judgment (screening answer or interview) runs through ONE function, `twin.runtime.rejudge_with_evidence`: the same judge prompt, the same reconciliation, the same contradiction and claim contracts, the same second opinion on any negative. Screening calls it after an answer; `twin.interview_rejudge.rejudge_from_interview` calls it after an interview (D68, D76).

After an interview, deterministic rules (`intelligence.interview_evidence.apply_interview_rules`, D77) decide what the judge's proposal may do:

- **Raise**: an unknown or partial requirement becomes shown only on a verified interview quote that says what was done (content, not confidence).
- **Contradict**: only the candidate's own verbatim denial in the interview. An interviewer's doubt or a low rating never contradicts.
- **Conflict**: the resume says one thing and the interview the other, or the interview says both. The state becomes `unknown` with both quotes as `sources_disagree` contradictions; a must-have conflict sends the person to lane 4 and opens a "Needs you" item. No source wins silently.
- **Keep**: anything else, including a vague, confident or hypothetical answer, and a rating with no written note. Missing is not negative.
- **Discussed, not shown** (D77 addition 1): when the interview covered a must-have (the brief kept the candidate's own verified words about it) and none of those words counts, the read shows "Discussed in the interview, not shown" beside it, in the Twin's voice. It changes no state, eligibility or lane and never counts against the candidate; with no such quote nothing is shown.
- **A conflict stays with the recruiter**: once a requirement holds a `sources_disagree` conflict, nothing that arrives later (a screening answer, another reading) re-judges or settles it (`select_rejudged`).
- **Raising is approved on condition** (D77 addition 2): the live benchmark run must show no new false positives against main; if it does, raising is tightened before merge.

Every re-judgment after an interview is a new `Decision` (immutable) whose `supersedes_decision_id` names the one it replaces, with a Twin timeline line in recruiter words. Status, stage, emails and invitations are untouched; a recruiter's own decision stands and the new read sits beside it. When every must-have is settled after the interview, the Twin closes its own "must-haves open" and "screening answer inconclusive" notes (they are no longer true); nothing a recruiter or a question is waiting on is closed.

## Decision record (immutable)

```text
Decision
  id, organization_id
  candidate_application_id, hiring_goal_id
  decision_type
  lane
  eligibility_status
  reason                    # recruiter language
  evidence_ids[]
  requirement_states{}      # snapshot
  function_state
  next_action               # from allowed set
  twin_run_id
  decision_policy_version
  created_by                # twin | recruiter | hiring_manager | system
  created_at
```

### Slice 1 decision_type values

`not_relevant` · `promising` · `needs_investigation` · `hold` · `progress` (interview-level intent, not yet an interview action)

No `score_band_screen`. Screening as an action is out of slice 1.

## Next action

Allowed set is produced by policy, not free-form LLM.

Slice 1 allowed actions: `record_decision`, `create_attention_item`, `stop`.

Later: `send_screening`, `send_message`, `schedule_interview`, `update_ats`, …

Expected-value-of-information for screening (later):

```text
promising? — no → stop
important requirement unknown? — no → continue
could the answer change the decision? — no → stop
authorized? — yes → screen for that requirement only
```

## Confidence

Epistemic: coverage and quality of evidence for **core requirements**, contradictions, source reliability, parse quality.

Not: “high confidence because the resume parsed.”  
Not: a public fake-precise percentage. Internal scalar optional; UI uses qualitative: strong evidence / mixed / insufficient.

## Recruiter override

A recruiter Decision does not delete the Twin Decision. Both remain. A Twin read made after an interview never replaces a recruiter's decision; it is shown beside it. Override is a learning signal (MemoryRecord + eval case), not a silent rewrite.

## Historical replay

Decisions pin requirement version + evidence ids + policy version. Changing the goal creates a new version; old decisions stay.

## What we will not store as the ranking key

`finalScore`, `percentileRank`, `semanticScore`, dimension weights. If a researcher wants a scalar for eval dashboards, it lives in Twin Lab, not in the product schema as truth.

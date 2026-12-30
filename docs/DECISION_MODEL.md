# Decision model

How findings about single requirements become a group, and then a person's decision. The rules are in
[`eligibility.py`](../apps/api/src/recruiter_ai/intelligence/eligibility.py) and
[`shortlisting.py`](../apps/api/src/recruiter_ai/agents/shortlisting.py). No model output can override them. How a finding
is made: [EVIDENCE_MODEL.md](EVIDENCE_MODEL.md).

## Eligibility

| Condition, checked in this order | Result |
|---|---|
| The role has no must-haves | Pending: a recruiter reviews |
| A must-have is `contradicted` | Not eligible |
| A must-have of type skill or function is `absent` | Not eligible |
| Any must-have is anything other than `supported`, or was not judged | Pending |
| The person's field of work differs or is unclear | Pending: never "not eligible" for this alone |
| Every must-have is `supported` | Eligible |

Nice-to-haves never change eligibility.

## Groups

| Lane | When | Recruiter sees |
|---|---|---|
| 1 | Eligible | Strong match |
| 2 | Pending on something a question could settle | Possible match, with a drafted question |
| 3 | Not eligible | Not a match. They are not rejected: only a recruiter can do that |
| 4 | A person has to judge: a different field, no must-haves, or sources that disagree | Your call |
| 5 | Not assessable, or still open after an answer | Still open |

The model's suggestion can only choose between two labels inside lane 1.

## Sources of evidence and re-judgment

A requirement judgment can rest on four sources. Each piece of evidence carries `source_type`, and the recruiter sees it named:

| `source_type` | Shown as | Whose words |
|---|---|---|
| resume | From the resume | the candidate's |
| screening answer | From their answer | the candidate's |
| `interview` | From the interview | the candidate's, from a transcript added with consent |
| `interviewer` | Interviewer's note | the interviewer's: a person's view of the candidate |

Re-judgment (screening answer or interview) runs through ONE function, `twin.runtime.rejudge_with_evidence`: the same judge prompt, the same reconciliation, the same contradiction and claim contracts, the same second opinion on any negative. Screening calls it after an answer; `twin.interview_rejudge.rejudge_from_interview` calls it after an interview.

After an interview, deterministic rules (`intelligence.interview_evidence.apply_interview_rules`) decide what the judge's proposal may do:

- **Raise**: an unknown or partial requirement becomes shown only on a verified interview quote that says what was done (content, not confidence).
- **Contradict**: only the candidate's own verbatim denial in the interview. An interviewer's doubt or a low rating never contradicts.
- **Conflict**: the resume says one thing and the interview the other, or the interview says both. The state becomes `unknown` with both quotes as `sources_disagree` contradictions; a must-have conflict sends the person to lane 4 and opens a "Needs you" item. No source wins silently.
- **Keep**: anything else, including a vague, confident or hypothetical answer, and a rating with no written note. Missing is not negative.
- **Discussed, not shown**: when the interview covered a must-have (the brief kept the candidate's own verified words about it) and none of those words counts, the read shows "Discussed in the interview, not shown" beside it, in the assistant's voice. It changes no state, eligibility or lane and never counts against the candidate; with no such quote nothing is shown.
- **A conflict stays with the recruiter**: once a requirement holds a `sources_disagree` conflict, nothing that arrives later (a screening answer, another reading) re-judges or settles it (`select_rejudged`).

Every re-judgment after an interview is a new `Decision` (immutable) whose `supersedes_decision_id` names the one it replaces, with a timeline line in recruiter words. Status, stage, emails and invitations are untouched; a recruiter's own decision stands and the new read sits beside it. When every must-have is settled after the interview, the assistant closes its own "must-haves open" and "screening answer inconclusive" notes (they are no longer true); nothing a recruiter or a question is waiting on is closed.

## The decision record

A decision is never edited. It stores the state of each requirement, the evidence it cites, the group, the version of the
rules and who made it. A new read adds a row that points to the one it replaces. A recruiter's decision is its own row, with a
reason; the read stays beside it.

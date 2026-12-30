# FRONTEND SEARCH ROOM SPEC

> The original design, written before the code. Names and scope have moved on ("slice 1" was the first version built).
> Where this page and the code differ, the code is right. Start with [ARCHITECTURE.md](../ARCHITECTURE.md).

## 1. Product Intent
The Search Room is the core AI workspace for recruiters to interact with their Recruiter Twin. It is not a passive analytics dashboard nor a traditional ATS pipeline. It is an active workspace where the recruiter understands the Twin's investigations, reviews judgments based on evidence, and takes action when the Twin requests human attention.

## 2. Information Architecture
The Search Room prioritizes evidence-based decision-making. Information is structured to answer:
- Who am I reviewing? (Left)
- What did the Twin find about them? (Middle)
- What else is the Twin doing around this search? (Right)

## 3. Three-Column Layout
A persistent, three-column spatial model:
- **Left Column:** Candidate Navigator
- **Middle Column:** Twin Workspace
- **Right Column:** Twin Context

## 4. Column Responsibilities
- **Candidate Navigator:** Fast, scannable list of candidates for the current goal. Handles filtering and selection.
- **Twin Workspace:** The primary editorial space. Displays either the Search Room overview (when no candidate is selected) or the deep investigation for a selected candidate.
- **Twin Context:** Secondary, collapsible ambient context showing the Twin's recent activity and background work.

## 5. Search Room States
- **Goal Overview:** Twin summary and "What Needs You".
- **Candidate Investigation:** Detailed editorial view of a candidate.

## 6. Candidate Selection Behavior
Selection happens instantly and updates the Middle (Workspace) and Right (Context) columns without full page reloads. The Left (Navigator) persists selection state.

## 7. Empty State (No Candidate Selected)
When a Search Room loads without a specific candidate in the URL, the middle workspace displays:
- **Your Twin's Read:** Ambient summary (e.g., "I reviewed 10 candidates. 7 weren't a match, 2 look promising, and 1 needs your attention.")
- **What Needs You:** High-priority items requiring human judgment.
- **Recent Candidates:** Quick access to recent investigations.

## 8. Candidate Selected State
The middle workspace transitions to an editorial document flow:
1. Candidate Header & Judgment
2. Twin's Read (Narrative explanation)
3. Function (Target match vs mismatch)
4. Requirements (Confirmed must-haves & nice-to-haves)
5. Why (Detailed logic)
6. Evidence (Sourced quotes)
7. Twin Timeline (Chronological actions)

## 9. Needs-You State
When a candidate or goal requires human intervention, the UI escalates this via the "What Needs You" section in the empty state and distinct visual signifiers in the Navigator.

## 10. Scorecard Interaction
The Scorecard ("What we're looking for") does not occupy a persistent column. It acts as ambient context, accessible via a popover, drawer, or modal. It represents the confirmed hiring contract (Must-Haves and Nice-to-Haves) that the Twin executes against.

## 11. Twin Read
A human-readable, natural language summary of the Twin's perspective on the candidate or the overall search progress, positioned prominently to anchor the context before diving into evidence.

## 12. Receipts (Activity)
Located in the Right Column (Twin Context), activity receipts are human-readable logs of the Twin's actions (e.g., "Reviewed Jane Doe. Confirmed must-haves supported.") rather than raw system events.

## 13. Evidence
Evidence is treated as a first-class citizen. Requirement judgments are backed by direct quotes or summaries from the candidate's profile, accompanied by a "Verified" state. No raw JSON or internal IDs are exposed.

## 14. Timeline
A visual chronological history in the candidate workspace detailing the Twin's interaction with the profile, using human-readable event names (e.g., "Profile understood", "Role fit investigated").

## 15. Stage / Judgment / Eligibility Separation
The UI strictly maintains the semantic distinction:
- **Stage:** Pipeline progress (Applied, Investigating)
- **Judgment:** Twin's evaluation (Promising, Not a match, Needs you)
- **Eligibility:** Hard constraints (Eligible, Ineligible)
- **Function:** Role alignment (Matched, Doesn't match)

## 16. Responsive Behavior
- **Desktop:** All three columns visible (Right column collapsible).
- **Tablet:** Left and Middle columns visible. Right column collapses to a drawer.
- **Mobile:** Middle column only. Left and Right columns become accessible via drawers/sheets.

## 17. Accessibility Considerations
- Focus management when changing candidate selection.
- ARIA landmarks for the three columns (`navigation`, `main`, `complementary`).
- High contrast typography for evidence and metadata.

## 18. Keyboard Navigation
- Arrow keys to navigate the Candidate list in the Left Column.
- `Enter` to select a candidate.
- `Esc` to close modals/drawers or deselect a candidate.

## 19. URL / Routing Recommendation
- `/goals/[id]` for the Search Room empty state.
- `/goals/[id]?candidate=[candidate_id]` to maintain the Search Room layout while rendering the candidate investigation in the middle column.
- Keep `/applications/[id]` available strictly as an isolated direct fallback route.

## 20. API Data Requirements
- **Goal Overview:** Requires `GET /v1/hiring-goals/[id]`.
- **Candidate List:** Requires `GET /v1/hiring-goals/[id]/applications` returning lightweight representations (`ApplicationListOut`).
- **Candidate Detail:** Requires `GET /v1/applications/[id]` or an equivalent detailed endpoint that returns full requirements, evidence, judgments, and timeline.

## 21. Loading States
- Skeleton loaders for the Middle workspace when switching candidates.
- Ambient progress indicators for Twin activity in the Right column.
- Instant UI response for selection in the Left column.

## 22. Error States
- Graceful fallbacks for failed evidence loading.
- Clear error boundaries around the Middle and Right columns so the Candidate Navigator remains functional.

## 23. Future Integration Expansion
The Right Column is designed to eventually house integrations like ATS syncing status, email communications, and scheduling, without polluting the core Candidate Investigation workspace.

## 24. Explicitly Out-of-Scope Features
- Numerical scoring, match %, or weighted rankings.
- Complex ATS pipeline mechanics (e.g., drag-and-drop kanban boards).
- Complex automation controls and technical AI configuration.
- Analytics dashboards.

## 25. Visual Design Principles
- **Hierarchy over Decoration:** Use typography, spacing, and subtle surfaces instead of heavy borders and colored cards.
- **Identity:** Calm, premium, intelligent, fast, and trustworthy.
- **Inspiration:** Wispr Flow, Linear, Raycast, Notion, Ramp.

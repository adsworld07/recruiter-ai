"""Everyone interviewing in one interview (B-17): the named interviewer, then
any panelists. Each is checked for clashes and asked for their own feedback."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select

from recruiter_ai.domain.models.journey import Interview, InterviewPanelist


@dataclass(frozen=True)
class Person:
    name: str
    email: str | None = None
    user_id: UUID | None = None

    @property
    def address(self) -> str:
        return (self.email or "").strip().lower()

    def same_as(self, other: Person) -> bool:
        if self.user_id and other.user_id:
            return self.user_id == other.user_id
        if self.address and other.address:
            return self.address == other.address
        # Nobody to tell apart by account or address: the typed name is all there is.
        return not (self.user_id or self.address or other.user_id or other.address) and (
            self.name.strip().lower() == other.name.strip().lower())

    def wrote(self, feedback: Any) -> bool:
        """Whether this person gave this feedback. A name is enough when the form
        was filled in on their behalf."""
        if self.user_id and feedback.interviewer_user_id == self.user_id:
            return True
        if self.address and (feedback.reviewer_email or "").strip().lower() == self.address:
            return True
        return feedback.interviewer_name.strip().lower() == self.name.strip().lower()


def people_on(interview: Interview, panel: Iterable[InterviewPanelist]) -> list[Person]:
    return [Person(interview.interviewer_name, interview.interviewer_email, interview.interviewer_user_id),
            *(Person(p.name, p.email, p.user_id) for p in panel)]


def join_names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


async def panels(session, interview_ids: Iterable[UUID]) -> dict[UUID, list[InterviewPanelist]]:
    ids = list(interview_ids)
    out: dict[UUID, list[InterviewPanelist]] = {i: [] for i in ids}
    for p in (await session.execute(
        select(InterviewPanelist).where(InterviewPanelist.interview_id.in_(ids))
        .order_by(InterviewPanelist.created_at, InterviewPanelist.name))).scalars():
        out[p.interview_id].append(p)
    return out


async def interviewers(session, interview: Interview) -> list[Person]:
    return people_on(interview, (await panels(session, [interview.id]))[interview.id])

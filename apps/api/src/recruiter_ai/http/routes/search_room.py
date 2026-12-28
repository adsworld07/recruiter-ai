"""Search Room Twin API routes.

Dedicated endpoints for the Search Room Twin experience.
Uses existing auth (PrincipalDep) and tenant isolation (RepoDep).
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from recruiter_ai.domain.erasure_guard import erased_so_far
from recruiter_ai.domain.models.search_room import TwinConversation, TwinMessage
from recruiter_ai.domain.repositories import TenantRepository
from recruiter_ai.http.deps import DbDep, LlmDep, PrincipalDep, RepoDep, EmbeddingDep, SessionFactoryDep, SettingsDep

from sqlalchemy import select, func

_logger = logging.getLogger(__name__)
_turn_logger = logging.getLogger("recruiter_ai.search_room.turn")

router = APIRouter(prefix="/v1", tags=["search-room-twin"])


# ── Request / Response schemas ───────────────────────────────────────────

class ChatRequest(BaseModel):
    content: str
    conversation_id: str | None = None
    selected_candidate_id: str | None = None


class MessageOut(BaseModel):
    id: str
    role: str
    content: str
    message_type: str
    intent: str | None = None
    blocks: list[dict[str, Any]] | None = None
    sources: list[dict[str, Any]] | None = None
    latency_ms: int | None = None
    created_at: str
    feedback_rating: str | None = None


class AnswerFeedbackIn(BaseModel):
    rating: Literal["helpful", "wrong"] | None  # None takes a rating back
    reason: str | None = Field(default=None, max_length=2000)


class ActionExecuteRequest(BaseModel):
    candidate_id: str
    action_type: str
    action_payload: dict[str, Any]
    application_id: UUID | None = None
    # The card being answered: its saved message, and its place in it.
    message_id: UUID | None = None
    block_index: int | None = Field(default=None, ge=0)


class ActionDismissRequest(BaseModel):
    message_id: UUID
    block_index: int = Field(ge=0)


class ChatResponse(BaseModel):
    conversation_id: str
    message: MessageOut


class ConversationSummary(BaseModel):
    id: str
    title: str | None = None
    message_count: int = 0
    created_at: str
    updated_at: str


class ConversationDetail(BaseModel):
    id: str
    title: str | None = None
    hiring_goal_id: str
    messages: list[MessageOut] = Field(default_factory=list)
    created_at: str


# ── Helpers ──────────────────────────────────────────────────────────────

async def _validate_goal_ownership(
    repo: TenantRepository,
    hiring_goal_id: UUID,
) -> None:
    """Raise 404 if the hiring goal doesn't belong to this org."""
    goal = await repo.get_hiring_goal(hiring_goal_id)
    if goal is None:
        raise HTTPException(status_code=404, detail="Hiring goal not found")


def _message_out(msg: TwinMessage) -> MessageOut:
    return MessageOut(
        id=str(msg.id),
        role=msg.role,
        content=msg.content,
        message_type=msg.message_type,
        intent=msg.intent,
        blocks=msg.blocks,
        sources=msg.sources,
        latency_ms=msg.latency_ms,
        created_at=msg.created_at.isoformat(),
        feedback_rating=msg.feedback_rating,
    )


ERASED_MEANWHILE = "Someone's data was erased while I was answering, so I didn't keep this answer. Please ask again."


# ── Turn helpers (shared by both chat endpoints) ─────────────────────────

async def _open_turn(db, principal, hiring_goal_id: UUID, body: ChatRequest):
    """The conversation (the author's own, chat audit 1.5), the recruiter's
    message saved, the history before it, and how many people this workspace had
    erased when the answer was started (F1)."""
    from recruiter_ai.twin.search_room.action_log import ActionLog

    erased_before = await erased_so_far(db, principal.organization_id)

    if body.conversation_id:
        try:
            conversation_id = UUID(body.conversation_id)
        except ValueError:
            raise HTTPException(status_code=404, detail="Conversation not found")
        conversation = (await db.execute(
            select(TwinConversation).where(
                TwinConversation.id == conversation_id,
                TwinConversation.organization_id == principal.organization_id,
                TwinConversation.hiring_goal_id == hiring_goal_id,
                TwinConversation.user_id == principal.user_id,
            )
        )).scalar_one_or_none()
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found")
    else:
        conversation = TwinConversation(
            organization_id=principal.organization_id,
            hiring_goal_id=hiring_goal_id,
            user_id=principal.user_id,
            title=body.content[:80],
        )
        db.add(conversation)
        await db.flush()

    history = (await db.execute(
        select(TwinMessage)
        .where(
            TwinMessage.conversation_id == conversation.id,
            TwinMessage.organization_id == principal.organization_id,
        )
        .order_by(TwinMessage.created_at.asc())
    )).scalars().all()
    db.add(TwinMessage(
        organization_id=principal.organization_id,
        conversation_id=conversation.id,
        role="user",
        content=body.content,
        message_type="text",
    ))
    await db.flush()
    conversation_history = [
        ActionLog(
            conversation_id=str(m.conversation_id),
            role=m.role,
            content=m.content,
            intent=m.intent,
            tool_calls=(m.tool_calls or {}).get("calls") if isinstance(m.tool_calls, dict) else None,
            blocks=m.blocks,
            focus=(m.tool_calls or {}).get("focus") if isinstance(m.tool_calls, dict) else None,
        )
        for m in history
    ]
    return conversation, conversation_history, erased_before


async def _keep(db, conversation: TwinConversation, response, erased_before: int):
    """The answer to show and save. If someone was erased while it was being
    written, it may be about them, and so may the question: neither is kept (F1)."""
    if await erased_so_far(db, conversation.organization_id, before_saving=True) == erased_before:
        return response
    from recruiter_ai.domain.erasure import ERASED
    from recruiter_ai.twin.search_room.engine import TwinResponse

    asked = (await db.execute(select(TwinMessage).where(
        TwinMessage.conversation_id == conversation.id, TwinMessage.role == "user")
        .order_by(TwinMessage.created_at.desc()).limit(1))).scalar_one()
    if conversation.title == asked.content[:80]:
        conversation.title = None
    asked.content = ERASED
    return TwinResponse(intent="error", blocks=[{"type": "error", "message": ERASED_MEANWHILE, "recoverable": True}],
                        turn={"route": None, "intent": "error", "fallback": True, "error": "ErasedMeanwhile"})


def _save_reply(db, principal, conversation: TwinConversation, response) -> TwinMessage:
    """The Twin's reply, with how it was answered (chat audit 2.3): the turn
    record goes on the row and in one `search_room.turn` log line."""
    turn = response.turn or {"intent": response.intent, "fallback": response.intent == "error"}
    _turn_logger.info("search_room.turn %s", json.dumps({
        "organization_id": str(principal.organization_id), "conversation_id": str(conversation.id), **turn,
    }, default=str))
    text = "\n".join(b.get("content", "") for b in response.blocks if b.get("type") == "text").strip()
    msg = TwinMessage(
        organization_id=principal.organization_id,
        conversation_id=conversation.id,
        role="assistant",
        content=text or json.dumps(response.blocks),
        message_type="structured",
        intent=response.intent,
        tool_calls={"calls": response.tool_calls, "focus": response.focus, "turn": turn},
        sources=response.sources,
        blocks=response.blocks,
        latency_ms=response.latency_ms,
    )
    db.add(msg)
    conversation.message_count = (conversation.message_count or 0) + 2
    conversation.updated_at = datetime.now(UTC)
    return msg


# ── Chat endpoint ────────────────────────────────────────────────────────

@router.post("/hiring-goals/{hiring_goal_id}/search-room/twin/chat")
async def chat_with_twin(
    hiring_goal_id: UUID,
    body: ChatRequest,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
    session_factory: SessionFactoryDep,
    llm: LlmDep,
    embedding: EmbeddingDep,
) -> ChatResponse:
    """Send a message to the Search Room Twin and receive a structured response."""
    from recruiter_ai.twin.search_room.engine import process_query

    await _validate_goal_ownership(repo, hiring_goal_id)
    conversation, history, erased_before = await _open_turn(db, principal, hiring_goal_id, body)
    response = await process_query(
        query=body.content,
        session_factory=session_factory,
        hiring_goal_id=hiring_goal_id,
        repo=repo,
        llm=llm,
        embedding_gateway=embedding,
        conversation_history=history or None,
        selected_candidate_id=body.selected_candidate_id,
    )
    response = await _keep(db, conversation, response, erased_before)
    msg = _save_reply(db, principal, conversation, response)
    await db.flush()
    return ChatResponse(conversation_id=str(conversation.id), message=_message_out(msg))


# ── Streaming chat endpoint ─────────────────────────────────────────────

def _sse(event: str, data: Any) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/hiring-goals/{hiring_goal_id}/search-room/twin/chat/stream")
async def chat_with_twin_stream(
    hiring_goal_id: UUID,
    body: ChatRequest,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
    llm: LlmDep,
    session_factory: SessionFactoryDep,
    embedding_gateway: EmbeddingDep,
) -> StreamingResponse:
    """Send a message and receive a streaming SSE response.

    Events:
      message.started  — query accepted
      message.block.created — a complete block, in order (text included)
      message.completed — response finished
      message.error — an error occurred (the turn is still saved)
    """
    await _validate_goal_ownership(repo, hiring_goal_id)
    conversation, history, erased_before = await _open_turn(db, principal, hiring_goal_id, body)
    conversation_id = conversation.id

    async def event_stream():
        # The request's own session is saved and closed before the first word is
        # sent (F5); this reply outlives it, so it has one of its own.
        async with session_factory() as own:
            async for part in answer(own):
                yield part

    async def answer(db):
        from recruiter_ai.twin.search_room.engine import TwinResponse, process_query

        import asyncio

        from recruiter_ai.twin.search_room import progress

        repo = TenantRepository(db, principal.organization_id)
        conversation = await db.get(TwinConversation, conversation_id)
        yield _sse("message.started", {"conversation_id": str(conversation_id)})
        # The answer is worked out in a task; what it reports along the way is
        # forwarded as it happens (chat audit 1.3).
        updates: asyncio.Queue[str] = asyncio.Queue()
        token = progress.listen(updates.put_nowait)
        try:
            task = asyncio.create_task(process_query(
                query=body.content,
                hiring_goal_id=hiring_goal_id,
                repo=repo,
                llm=llm,
                conversation_history=history or None,
                selected_candidate_id=body.selected_candidate_id,
                session_factory=session_factory,
                embedding_gateway=embedding_gateway,
            ))
        finally:
            progress.stop(token)  # the task keeps its own copy of the context
        last = None
        try:
            while not task.done():
                getter = asyncio.ensure_future(updates.get())
                done, _ = await asyncio.wait({task, getter}, return_when=asyncio.FIRST_COMPLETED)
                if getter in done:
                    text = getter.result()
                    if text != last:
                        last = text
                        yield _sse("message.progress", {"text": text})
                else:
                    getter.cancel()
        finally:
            if not task.done():  # the recruiter left: stop working on an answer nobody will read
                task.cancel()
        try:
            response = task.result()
        except Exception as exc:
            from recruiter_ai.llm.gateway import find_daily_limit

            limit = find_daily_limit(exc)
            if limit is not None:
                message = (
                    "Your workspace has reached today's AI limit. It resets at "
                    f"{limit.resets_at.strftime('%H:%M UTC')}."
                )
            else:
                _logger.exception("search_room_message_failed")
                message = "Twin could not process this right now."
            # The question and the failure are kept, so the conversation
            # reads the same after a reload (chat audit 1.5).
            failed = TwinResponse(
                intent="error", blocks=[{"type": "error", "message": message, "recoverable": True}],
                turn={"route": None, "intent": "error", "fallback": True, "error": type(exc).__name__,
                      "limit_reached": limit is not None},
            )
            failed = await _keep(db, conversation, failed, erased_before)
            saved = _save_reply(db, principal, conversation, failed)
            await db.commit()
            yield _sse("message.error", {
                "message": message, "conversation_id": str(conversation.id), "message_id": str(saved.id),
            })
            return

        # Saved before it is shown: what the recruiter reads is always kept, and
        # a slow reader holds no lock an erasure is waiting for.
        response = await _keep(db, conversation, response, erased_before)
        saved = _save_reply(db, principal, conversation, response)
        await db.commit()

        # Every block, text included, as one complete unit in order, so the
        # live answer renders exactly as it does when reloaded (chat audit
        # 0.6: concatenated text deltas glued sentences together and moved
        # all text above the cards).
        for block in response.blocks:
            yield _sse("message.block.created", block)
        # Sources, unless the answer already carried them as a source_list
        # block (sending both showed every source twice).
        if response.sources and not any(b.get("type") == "source_list" for b in response.blocks):
            yield _sse("message.block.created", {"type": "source_list", "sources": response.sources})

        yield _sse("message.completed", {
            "intent": response.intent, "latency_ms": response.latency_ms, "conversation_id": str(conversation.id),
            "message_id": str(saved.id),  # what "Helpful" / "Something's wrong" refer to (2.2)
        })

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── Feedback on one answer (chat audit 2.2) ──────────────────────────────

ANSWER_THANKS = "Thanks. This helps me answer better."
ANSWER_REPORTED = "Thanks. The Recruiter AI team reads every report and will look at this answer."


@router.post("/hiring-goals/{hiring_goal_id}/search-room/twin/messages/{message_id}/feedback")
async def rate_answer(
    hiring_goal_id: UUID,
    message_id: UUID,
    body: AnswerFeedbackIn,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
    settings: SettingsDep,
    request: Request,
) -> dict[str, Any]:
    """"Helpful" or "Something's wrong" on one of the Twin's answers, by the
    person it answered. "Something's wrong" also files a "Report a problem"
    report linked to the answer (routed and erased like any other report);
    the rating itself is stored on the answer and never holds free text."""
    from recruiter_ai.domain.models.user import PilotFeedback
    from recruiter_ai.http.routes.feedback import email_report
    from recruiter_ai.infra import ratelimit

    await _validate_goal_ownership(repo, hiring_goal_id)
    msg = (await db.execute(
        select(TwinMessage)
        .join(TwinConversation, TwinConversation.id == TwinMessage.conversation_id)
        .where(
            TwinMessage.id == message_id,
            TwinMessage.organization_id == principal.organization_id,
            TwinMessage.role == "assistant",
            TwinConversation.hiring_goal_id == hiring_goal_id,
            TwinConversation.user_id == principal.user_id,
        )
    )).scalar_one_or_none()
    if msg is None:
        raise HTTPException(status_code=404, detail="Answer not found")

    if body.rating == "wrong":
        await ratelimit.enforce(request, ratelimit.FEEDBACK_PER_USER, str(principal.user_id))
    msg.feedback_rating = body.rating
    msg.feedback_at = datetime.now(UTC) if body.rating else None
    report = None
    if body.rating == "wrong":
        reason = (body.reason or "").strip()
        report = PilotFeedback(
            organization_id=principal.organization_id,
            user_id=principal.user_id,
            twin_message_id=msg.id,
            page_path=f"/goals/{hiring_goal_id}",
            message=(
                f"A Twin answer was marked wrong. Reason: {reason}" if reason
                else "A Twin answer was marked wrong (no reason given)."
            ) + f"\nAnswer id: {msg.id}",
        )
        db.add(report)
    await db.commit()
    _turn_logger.info("search_room.feedback %s", json.dumps({
        "organization_id": str(principal.organization_id), "message_id": str(msg.id),
        "rating": body.rating, "intent": msg.intent,
        "route": ((msg.tool_calls or {}).get("turn") or {}).get("route") if isinstance(msg.tool_calls, dict) else None,
    }))
    if report is not None:
        await email_report(db, principal, settings, report)
        return {"rating": body.rating, "report_id": str(report.id), "message": ANSWER_REPORTED}
    return {"rating": body.rating, "message": ANSWER_THANKS if body.rating else ""}


# ── Conversation list ────────────────────────────────────────────────────

@router.get("/hiring-goals/{hiring_goal_id}/search-room/twin/conversations")
async def list_conversations(
    hiring_goal_id: UUID,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
) -> list[ConversationSummary]:
    """List all Twin conversations for a hiring goal."""
    await _validate_goal_ownership(repo, hiring_goal_id)

    result = await db.execute(
        select(TwinConversation)
        .where(
            TwinConversation.organization_id == principal.organization_id,
            TwinConversation.hiring_goal_id == hiring_goal_id,
            TwinConversation.user_id == principal.user_id,
        )
        .order_by(TwinConversation.updated_at.desc())
    )
    conversations = result.scalars().all()

    return [
        ConversationSummary(
            id=str(c.id),
            title=c.title,
            message_count=c.message_count,
            created_at=c.created_at.isoformat(),
            updated_at=c.updated_at.isoformat(),
        )
        for c in conversations
    ]


# ── Conversation detail ─────────────────────────────────────────────────

@router.get("/search-room/twin/conversations/{conversation_id}")
async def get_conversation(
    conversation_id: UUID,
    principal: PrincipalDep,
    db: DbDep,
) -> ConversationDetail:
    """Get a conversation with all its messages."""
    result = await db.execute(
        select(TwinConversation).where(
            TwinConversation.id == conversation_id,
            TwinConversation.organization_id == principal.organization_id,
            TwinConversation.user_id == principal.user_id,  # a conversation is its author's (1.5)
        )
    )
    conversation = result.scalar_one_or_none()
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")

    msgs_result = await db.execute(
        select(TwinMessage)
        .where(
            TwinMessage.conversation_id == conversation_id,
            TwinMessage.organization_id == principal.organization_id,
        )
        .order_by(TwinMessage.created_at.asc())
    )
    messages = msgs_result.scalars().all()

    return ConversationDetail(
        id=str(conversation.id),
        title=conversation.title,
        hiring_goal_id=str(conversation.hiring_goal_id),
        messages=[_message_out(m) for m in messages],
        created_at=conversation.created_at.isoformat(),
    )


# ── Action Execution ──────────────────────────────────────────────────

async def _lock_card(db, principal, hiring_goal_id: UUID, message_id: UUID, index: int) -> tuple[TwinMessage, dict[str, Any]]:
    """The confirmation card in the recruiter's own chat, locked, so two clicks
    (or a click after a reload) can't both act on it."""
    msg = (await db.execute(
        select(TwinMessage)
        .join(TwinConversation, TwinConversation.id == TwinMessage.conversation_id)
        .where(
            TwinMessage.id == message_id,
            TwinMessage.organization_id == principal.organization_id,
            TwinConversation.hiring_goal_id == hiring_goal_id,
            TwinConversation.user_id == principal.user_id,
        )
        .with_for_update(of=TwinMessage)
    )).scalar_one_or_none()
    blocks = (msg.blocks or []) if msg else []
    if msg is None or index >= len(blocks) or blocks[index].get("type") != "action_confirmation":
        raise HTTPException(status_code=404, detail="That request is no longer in this chat. Nothing was changed.")
    return msg, blocks[index]


def _close_card(msg: TwinMessage, index: int, outcome: str) -> None:
    msg.blocks = [{**b, "outcome": outcome} if i == index else b for i, b in enumerate(msg.blocks or [])]


@router.post("/hiring-goals/{hiring_goal_id}/search-room/twin/actions/dismiss")
async def dismiss_twin_action(
    hiring_goal_id: UUID, request: ActionDismissRequest, principal: PrincipalDep, db: DbDep,
) -> dict[str, Any]:
    """"Not now": the card stays answered when the chat is reopened."""
    msg, card = await _lock_card(db, principal, hiring_goal_id, request.message_id, request.block_index)
    if not card.get("outcome"):
        _close_card(msg, request.block_index, "dismissed")
    outcome = card.get("outcome") or "dismissed"
    await db.commit()
    return {"status": outcome}


@router.post("/hiring-goals/{hiring_goal_id}/search-room/twin/actions/execute")
async def execute_twin_action(
    hiring_goal_id: UUID,
    request: ActionExecuteRequest,
    principal: PrincipalDep,
    repo: RepoDep,
    db: DbDep,
) -> dict[str, Any]:
    """Execute a Twin action the recruiter confirmed (G-17).

    update_stage records a recruiter decision through the G-05 path (reason
    required, internal only, 72 h undo). add_note keeps the recruiter's words
    on the candidate, beside notes added there.
    """
    from recruiter_ai.domain.recruiter_decisions import ACTIONS, describe, record_decision, withdraw_rejection_after_undo

    goal = await repo.get_hiring_goal(hiring_goal_id)
    if not goal:
        raise HTTPException(status_code=404, detail="Hiring goal not found")
    if request.action_type not in ("update_stage", "add_note"):
        raise HTTPException(status_code=501, detail="This action is not available yet. Nothing was changed.")
    msg = None
    if request.message_id is not None and request.block_index is not None:
        msg, card = await _lock_card(db, principal, hiring_goal_id, request.message_id, request.block_index)
        if card.get("outcome") == "recorded":
            return {"status": "recorded", "already": True}
        # What is recorded is what the card showed. A card with no reason asks for one,
        # so only then the words typed on it are taken too.
        shown = dict(card["action_payload"])
        if card["action_type"] == "update_stage" and not shown.get("reason"):
            shown["reason"] = str(request.action_payload.get("reason") or "").strip()[:2000]
        request = request.model_copy(update={
            "action_type": card["action_type"], "action_payload": shown,
            "application_id": UUID(str(card["application_id"])),
        })
    action = request.action_payload.get("action")
    reason = str(request.action_payload.get("reason") or "").strip()
    if request.action_type == "update_stage" and action not in ACTIONS:
        raise HTTPException(status_code=422, detail="Unknown action.")
    if request.application_id is None:
        raise HTTPException(status_code=422, detail="application_id is required.")
    app = await repo.get_application(request.application_id)
    if app is None or app.hiring_goal_id != hiring_goal_id:
        raise HTTPException(status_code=404, detail="Candidate not found in this search.")
    if request.action_type == "add_note":
        from recruiter_ai.http.routes.journey import NoteIn, create_note

        text = str(request.action_payload.get("note") or "").strip()[:5000]
        if not text:
            raise HTTPException(status_code=422, detail="The note is empty.")
        if msg is not None:
            _close_card(msg, request.block_index, "recorded")  # saved with the note, in one commit
        return {"status": "recorded", "note": await create_note(app.id, NoteIn(title="Note", body=text), db, repo, principal)}
    decision = await record_decision(
        db,
        repo,
        application_id=app.id,
        action=action,
        reason=reason if len(reason) >= 3 else "Decided in Ask your Twin. No reason was given.",
        user_id=principal.user_id,
        user_label=principal.name or principal.email,
    )
    if action != "reject":  # as on their page: a changed mind withdraws an unsent rejection email (D26)
        await withdraw_rejection_after_undo(db, repo, application_id=app.id, user_id=principal.user_id)
    if msg is not None:
        _close_card(msg, request.block_index, "recorded")
    await db.commit()
    return {"status": "recorded", "decision": describe(decision, is_current=True)}

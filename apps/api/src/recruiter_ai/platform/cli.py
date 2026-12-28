"""D30: grant or revoke Recruiter AI staff access from the server.

The first owner cannot be made from the dashboard (nobody can sign in to it
yet), so it is made here, by someone with shell access to the API:

    python -m recruiter_ai.platform.cli grant founder@recruiter-ai.example --role owner
    python -m recruiter_ai.platform.cli revoke someone@recruiter-ai.example
    python -m recruiter_ai.platform.cli list

The person must already have a Recruiter AI account (sign up first). Every change
is recorded in platform_audit_events with no actor (the command line).
"""

from __future__ import annotations

import argparse
import asyncio
import sys

from sqlalchemy import select

from recruiter_ai.domain.models.user import User
from recruiter_ai.infra.db import create_engine, create_session_factory
from recruiter_ai.infra.settings import get_settings
from recruiter_ai.platform import access


async def _run(args: argparse.Namespace) -> int:
    settings = get_settings()
    engine = create_engine(settings)
    factory = create_session_factory(engine)
    try:
        async with factory() as db:
            if args.command == "list":
                rows = (await db.execute(select(User).where(User.platform_role.is_not(None)).order_by(User.email))).scalars()
                for user in rows:
                    print(f"{user.platform_role:9} {user.email}")
                return 0
            user = (await db.execute(select(User).where(User.email == args.email))).scalar_one_or_none()
            if user is None:
                print(f"No account uses {args.email}. Sign up first, then run this again.", file=sys.stderr)
                return 1
            if args.command == "grant":
                before = user.platform_role
                user.platform_role = args.role
                await access.record(
                    db, actor_user_id=None, action="staff.granted", target_user_id=user.id,
                    reason="command line", details={"role": args.role, "previous": before},
                )
                await db.commit()
                print(f"{user.email} is now Recruiter AI {args.role}. Sign out and in again, then open /admin.")
                return 0
            # revoke
            if user.platform_role is None:
                print(f"{user.email} is not Recruiter AI staff.")
                return 0
            if user.platform_role == access.PlatformRole.OWNER.value and await access.owner_count(db) <= 1:
                print("This is the only owner. Grant another owner first.", file=sys.stderr)
                return 1
            before = user.platform_role
            user.platform_role = None
            await access.record(
                db, actor_user_id=None, action="staff.revoked", target_user_id=user.id,
                reason="command line", details={"previous": before},
            )
            await db.commit()
            print(f"{user.email} is no longer Recruiter AI staff.")
            return 0
    finally:
        await engine.dispose()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m recruiter_ai.platform.cli", description="Recruiter AI staff access")
    sub = parser.add_subparsers(dest="command", required=True)
    grant = sub.add_parser("grant", help="make an existing account Recruiter AI staff")
    grant.add_argument("email")
    grant.add_argument("--role", choices=[r.value for r in access.PlatformRole], default="owner")
    revoke = sub.add_parser("revoke", help="remove Recruiter AI staff access")
    revoke.add_argument("email")
    sub.add_parser("list", help="list Recruiter AI staff")
    return asyncio.run(_run(parser.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(main())

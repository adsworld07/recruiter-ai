"""Fill a LOCAL database with a synthetic demo: four workspaces, their roles and a few hundred candidates.

Every person, company and email address is invented (@example.invalid receives
no mail). Refuses anything but a development or test database on this machine.

    cd apps/api && .venv/bin/python scripts/seed_demo.py

Creates two logins, both with the password in SEED_PASSWORD (default: demo-password-1):
  recruiter@demo.example   a recruiter's workspace with three roles
  owner@demo.example       platform staff: also sees /admin
"""

from __future__ import annotations

import argparse
import asyncio
import os
import random
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

API = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(API / "src"), str(API)]

from sqlalchemy import select  # noqa: E402
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine  # noqa: E402
from tests import quality_support as qs  # noqa: E402
from recruiter_ai.domain.models.user import User  # noqa: E402
from recruiter_ai.infra.passwords import hash_password  # noqa: E402
from recruiter_ai.infra.settings import get_settings  # noqa: E402
from sqlalchemy.engine import make_url  # noqa: E402

# (workspace, account status, size, [(role title, function label)], how often the recruiter overrules)
WORKSPACES = [
    (
        "Northwind Talent",
        "active",
        150,
        [
            ("Senior Backend Engineer", "Software Engineering"),
            ("Data Engineer", "Data Engineering"),
            ("Product Manager", "Product Management"),
        ],
        0.18,
    ),
    (
        "Brightpath Staffing",
        "active",
        110,
        [("Account Executive", "Sales"), ("Growth Marketer", "Marketing"), ("Operations Lead", "Operations")],
        0.25,
    ),
    (
        "Kestrel Labs",
        "active",
        70,
        [
            ("Product Designer", "Product Design"),
            ("Frontend Engineer", "Software Engineering"),
            ("Talent Partner", "Recruiting"),
        ],
        0.12,
    ),
    ("Juniper & Co", "active", 3, [("Office generalist", None)], 0.2),
    ("Practice workspace", "internal", 40, [("Demo Backend Engineer", "Software Engineering")], 0.0),
]
FIRST = "Asha Bilal Chitra Dev Esha Farid Gauri Harsh Ila Jatin Kiran Leela Manav Nisha Omar Pooja Rohit Sana Tarun Uma".split()
LAST = "Testwala Sampleton Mockridge Fakhri Demore Placeholt Syntho Examplar Fixtureson Stubbs".split()
LANE_WEIGHTS = {"1": 0.3, "2": 0.25, "3": 0.3, "4": 0.1, "5": 0.05}


def history(rng: random.Random, overrule: float) -> list[tuple]:
    if rng.random() < 0.04:
        return [("failed_read",)]
    lane = rng.choices(list(LANE_WEIGHTS), weights=list(LANE_WEIGHTS.values()))[0]
    steps: list[tuple] = [("twin", lane, rng.choice([1, 2, 3, 5, 8, 15, 40]))]
    if rng.random() < 0.2:
        return steps  # not decided yet
    agree = {"1": "advance", "3": "reject", "5": "hold"}.get(lane) or rng.choice(["advance", "reject", "hold"])
    other = {"advance": "reject", "reject": "advance", "hold": "advance"}[agree]
    action = other if rng.random() < overrule else agree
    if action == "advance" and rng.random() < 0.3:
        steps += [("feedback",), ("rejudge", rng.choice([lane, "1", "4"]))]
    steps.append(("recruiter", action))
    if rng.random() < 0.06:
        steps.append(("undo",))
        if rng.random() < 0.5:
            steps.append(("recruiter", agree))
    if steps[-1] == ("recruiter", "advance") and rng.random() < 0.12:
        steps += [("recruiter", "offer_made"), ("recruiter", "hired")]
    return steps


async def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--seed", type=int, default=78)
    args = p.parse_args()
    settings = get_settings()
    url = settings.database_url
    if settings.app_env == "production" or make_url(url).host not in ("127.0.0.1", "localhost", "::1"):
        raise SystemExit("Refusing: this only fills a development or test database on this machine (check APP_ENV and DATABASE_URL).")
    password = hash_password(os.environ.get("SEED_PASSWORD", "demo-password-1"))
    engine = create_async_engine(url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    rng = random.Random(args.seed)
    now = datetime.now(UTC)
    async with factory() as db:
        if (await db.execute(select(User).where(User.email == "owner@demo.example"))).first():
            raise SystemExit("Already seeded: this database has owner@demo.example. Reset it to seed again (docs/LOCAL_DEVELOPMENT.md).")
        hq = await qs.workspace(db, "Demo Staff", account_status="internal", email="owner@demo.example")
        logins = {hq.user_id: ("Demo Owner", "owner")}
        for name, status, size, roles, overrule in WORKSPACES:
            mine = name == "Northwind Talent"
            ws = await qs.workspace(db, name, account_status=status, email="recruiter@demo.example" if mine else None)
            if mine:
                logins[ws.user_id] = ("Demo Recruiter", None)
            goals = [await qs.role(db, ws, title, fn) for title, fn in roles]
            for i in range(size):
                added = now - timedelta(days=rng.uniform(0, 120), hours=rng.uniform(0, 23))
                await qs.application(
                    db,
                    ws,
                    rng.choice(goals),
                    history(rng, overrule),
                    added=added,
                    person={
                        "name": f"{rng.choice(FIRST)} {rng.choice(LAST)}",
                        "email": f"person{i}.{rng.randrange(10**6)}@example.invalid",
                    },
                )
        for user in (await db.execute(select(User).where(User.id.in_(logins)))).scalars():
            user.password_hash, user.email_verified_at = password, now
            user.name, user.platform_role = logins[user.id]
        await db.commit()
    await engine.dispose()
    print("Seeded. Sign in as recruiter@demo.example or owner@demo.example.")


if __name__ == "__main__":
    asyncio.run(main())

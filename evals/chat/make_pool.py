"""Writes evals/chat/pool.yaml: the synthetic 60-candidate search the chat
eval set asks about (chat audit 2.1).

Deterministic (fixed seed), so the committed pool.yaml can be regenerated
byte for byte. Every name and employer is fictional. Each resume line is
written from the candidate's requirement states, so the record and the
resume agree: "supported" has a line that shows it, "partially_supported" a
weaker one, "unknown" (not established) nothing at all, "contradicted" a line
that contradicts it. Extra lines (Rust, Go, startup, fintech, leading a team)
are mentions that are never judged, for the "who has worked at a startup?"
questions.

Run from the repo root: python -m evals.chat.make_pool
"""

from __future__ import annotations

import random
from pathlib import Path

import yaml

OUT = Path(__file__).with_name("pool.yaml")

ROLE = {
    "title": "Senior Backend Engineer",
    "function_label": "Software Engineering",
    "requirements": [
        {"name": "Python", "importance": "must_have"},
        {"name": "PostgreSQL", "importance": "must_have"},
        {"name": "Kubernetes", "importance": "preferred"},
        {"name": "AWS", "importance": "preferred"},
    ],
}

# The job page and the process so far, for questions about the job and the
# hiring. Days are relative to the run. Every name is fictional.
JOB = {
    "openings": 2, "opened_days_ago": 15, "seniority": "Senior", "location": "Bengaluru", "work_mode": "hybrid",
    "employment_type": "full_time",
    "description": (
        "We are hiring a Senior Backend Engineer for the payments platform team.\n"
        "You will design and run the services that move money for our customers.\n"
        "The team has eight engineers and works from the office three days a week.\n"
        "The compensation range is INR 35 to 45 lakh a year plus equity.\n"
        "You will report to the Head of Platform.\n"
    ),
}
JOURNEY = {
    "new_this_week": 8,
    "sources": [["upload", None], ["public_application", "linkedin"], ["sourcing:naukri", None]],
    "shortlisted_by_recruiter": ["Priya Sampleton", "Kunal Thakur"],
    "rejected_by_recruiter": ["Rahul Shah"],
    "interviews": [
        {"name": "Priya Sampleton", "type": "Technical", "interviewer": "Asha Menezes", "in_days": 3},
        {"name": "Kunal Thakur", "type": "Technical", "interviewer": "Dev Rangan", "in_days": -2},
    ],
    "feedback": [{"name": "Kunal Thakur", "interviewer": "Dev Rangan", "recommendation": "recommend",
                  "strengths": "Clear on schema design trade-offs.", "concerns": "Wants more time with Kubernetes."}],
    "messages": [{"name": "Priya Sampleton", "kind": "interview_invitation", "days_ago": 1}],
}

# Two people share each of these first names on purpose: Priya, Rahul, Anita.
NAMES = [
    "Priya Sampleton", "Priya Menon", "Rahul Verma", "Rahul Shah", "Anita Testwell", "Anita Kulkarni",
    "Arjun Mockley", "Meera Iyer", "Vikram Joshi", "Sneha Patil", "Karan Malhotra", "Divya Nair",
    "Rohan Gupta", "Kavya Reddy", "Aditya Rao", "Ishaan Kapoor", "Neha Bhatt", "Siddharth Jain",
    "Pooja Agarwal", "Nikhil Exampley", "Tanvi Chawla", "Varun Pillai", "Shreya Ghosh", "Manish Tiwari",
    "Ritika Saxena", "Harsh Vyas", "Aisha Khan", "Farhan Qureshi", "Lakshmi Subramanian", "Gaurav Testerly",
    "Zoya Mirza", "Abhishek Pandey", "Dipa Mockwell", "Kunal Thakur", "Nandini Hegde", "Omkar Kulkarni",
    "Simran Kaur", "Tejas Shetty", "Ananya Mukherjee", "Yash Choudhary", "Bhavna Sethi", "Chirag Doshi",
    "Esha Banerjee", "Faisal Ahmed", "Gita Krishnan", "Hemant Yadav", "Irfan Sheikh", "Jaya Prabhu",
    "Kiran Bhatia", "Leela Fernandes", "Mohit Arora", "Nisha Varghese", "Prakash Hegde", "Radhika Iyengar",
    "Sameer Kohli", "Tara Dutta", "Uday Bhosale", "Vidya Bhaskar", "Wasim Ansari", "Zubin Mistry",
]

LINES = {
    ("Python", "supported"): "Built and ran Python services in production for five years.",
    ("Python", "partially_supported"): "Wrote Python scripts for data cleanup.",
    ("Python", "contradicted"): "No Python in production; backend work has been in Java only.",
    ("PostgreSQL", "supported"): "Designed PostgreSQL schemas and tuned slow queries.",
    ("PostgreSQL", "partially_supported"): "Used PostgreSQL through an ORM.",
    ("PostgreSQL", "contradicted"): "Data work has been on MongoDB only; no relational databases.",
    ("Kubernetes", "supported"): "Ran production workloads on Kubernetes clusters.",
    ("Kubernetes", "partially_supported"): "Familiar with Kubernetes from a training course.",
    ("AWS", "supported"): "Deployed services on AWS (ECS, RDS, S3).",
    ("AWS", "partially_supported"): "Some exposure to the AWS console.",
}

EXTRAS = [
    ("rust", "Shipped a Rust command-line tool used by the data team."),
    ("go", "Wrote Go microservices for order routing."),
    ("startup", "Joined an early-stage startup as its fourth engineer."),
    ("fintech", "Built payment reconciliation at a fintech company."),
    ("lead", "Led a team of four engineers."),
]

MUST_STATES = ["supported"] * 5 + ["partially_supported"] * 2 + ["unknown"] * 2 + ["contradicted"]
PREF_STATES = ["supported"] * 2 + ["partially_supported"] + ["unknown"] * 3


def lane_for(states: dict[str, str], rng: random.Random) -> str:
    musts = [states["Python"], states["PostgreSQL"]]
    if all(s == "supported" for s in musts):
        return "1"
    if any(s == "contradicted" for s in musts):
        return "3"
    if any(s == "unknown" for s in musts):
        return "2"
    return "5" if rng.random() < 0.25 else "4"


def build() -> dict:
    rng = random.Random(20261214)
    people = []
    for i, name in enumerate(NAMES):
        first = name.split()[0]
        if i >= 56:  # the last four have not been read yet: no resume, no judgments
            people.append({"name": name, "lane": None, "states": {}, "extras": [], "resume": None})
            continue
        states = {
            "Python": rng.choice(MUST_STATES),
            "PostgreSQL": rng.choice(MUST_STATES),
            "Kubernetes": rng.choice(PREF_STATES),
            "AWS": rng.choice(PREF_STATES),
        }
        extras = sorted(rng.sample([k for k, _ in EXTRAS], rng.choice([0, 1, 1, 2])))
        lines = [f"{first} — Backend engineer.", "Seven years building web backends."]
        lines += [LINES[(req, st)] for req, st in states.items() if (req, st) in LINES]
        lines += [text for key, text in EXTRAS if key in extras]
        lines.append("B.Tech, Computer Science.")
        people.append({
            "name": name, "lane": lane_for(states, rng), "states": states, "extras": extras,
            "resume": "\n".join(lines) + "\n",
        })
    return {
        "note": "Synthetic. Every name and employer is fictional. Generated by evals/chat/make_pool.py; do not edit by hand.",
        "role": ROLE,
        "job": JOB,
        "journey": JOURNEY,
        "candidates": people,
    }


if __name__ == "__main__":
    OUT.write_text(yaml.safe_dump(build(), sort_keys=False, allow_unicode=True, width=200))
    print(f"wrote {OUT}")

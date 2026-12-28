"""J2 (G-02): the closed function taxonomy, approved by the operator on 2026-12-04
(J2).

Everything here is deterministic. The role's function and the candidate's are
both mapped onto the same 17 members; anything that cannot be mapped is UNKNOWN,
which means "needs confirmation", never "mismatch". A function difference never
makes a candidate ineligible on its own (D4) and never triggers a candidate
question (D11).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

# v2: language-named developer titles (D22). v3: lead titles ("QA Lead"); they
# name functions already approved, so no relationship or lane changes.
TAXONOMY_VERSION = "j2-v3"

SOFTWARE = "Software Engineering"
INFRA = "Infrastructure & Reliability"
DATA_ENG = "Data Engineering"
DATA_SCIENCE = "Data Science & Machine Learning"
ANALYTICS = "Data Analytics & BI"
QA = "QA & Test Engineering"
SECURITY = "Security Engineering"
ENG_MGMT = "Engineering Management"
PRODUCT = "Product Management"
PRODUCT_DESIGN = "Product Design"
VISUAL_DESIGN = "Brand & Visual Design"
MARKETING = "Marketing"
SALES = "Sales"
CUSTOMER = "Customer Success & Account Management"
OPERATIONS = "Operations"
PEOPLE = "People & Talent"
FINANCE = "Finance & Accounting"

# Section 1: the closed list (order = F1..F17).
FUNCTIONS: tuple[str, ...] = (
    SOFTWARE, INFRA, DATA_ENG, DATA_SCIENCE, ANALYTICS, QA, SECURITY, ENG_MGMT, PRODUCT,
    PRODUCT_DESIGN, VISUAL_DESIGN, MARKETING, SALES, CUSTOMER, OPERATIONS, PEOPLE, FINANCE,
)

# Section 2: stored labels mapped when read (no data migration). None = ambiguous -> UNKNOWN.
_SYNONYMS: dict[str, str | None] = {
    "software engineering": SOFTWARE,
    "backend engineering": SOFTWARE,
    "frontend engineering": SOFTWARE,
    "full-stack engineering": SOFTWARE,
    "full stack engineering": SOFTWARE,
    "devops": INFRA,
    "site reliability engineering": INFRA,
    "platform engineering": INFRA,
    "data engineering": DATA_ENG,
    "data science": DATA_SCIENCE,
    "machine learning": DATA_SCIENCE,
    "ml engineering": DATA_SCIENCE,
    "data & analytics": None,  # legacy candidate label; covered F3, F4 and F5
    "data and analytics": None,
    "data analytics": ANALYTICS,
    "business intelligence": ANALYTICS,
    "engineering management": ENG_MGMT,
    "product management": PRODUCT,
    "design": PRODUCT_DESIGN,
    "product design": PRODUCT_DESIGN,
    "ux design": PRODUCT_DESIGN,
    "marketing": MARKETING,
    "sales": SALES,
    "operations": OPERATIONS,
    "human resources": PEOPLE,
    "recruiting": PEOPLE,
    "talent acquisition": PEOPLE,
}
for _f in FUNCTIONS:
    _SYNONYMS.setdefault(_f.lower(), _f)

# Section 4: adjacency (symmetric by construction).
_ADJACENT_RAW: dict[str, tuple[str, ...]] = {
    SOFTWARE: (INFRA, DATA_ENG, DATA_SCIENCE, QA, SECURITY, ENG_MGMT),
    INFRA: (SOFTWARE, SECURITY),
    DATA_ENG: (SOFTWARE, DATA_SCIENCE, ANALYTICS),
    DATA_SCIENCE: (SOFTWARE, DATA_ENG, ANALYTICS),
    ANALYTICS: (DATA_ENG, DATA_SCIENCE),
    QA: (SOFTWARE,),
    SECURITY: (SOFTWARE, INFRA),
    ENG_MGMT: (SOFTWARE, PRODUCT),
    PRODUCT: (ENG_MGMT, PRODUCT_DESIGN),
    PRODUCT_DESIGN: (PRODUCT, VISUAL_DESIGN),
    VISUAL_DESIGN: (PRODUCT_DESIGN, MARKETING),
    MARKETING: (VISUAL_DESIGN, SALES),
    SALES: (MARKETING, CUSTOMER),
    CUSTOMER: (SALES,),
    OPERATIONS: (PRODUCT, PEOPLE, FINANCE),
    PEOPLE: (OPERATIONS,),
    FINANCE: (OPERATIONS,),
}
ADJACENT: frozenset[frozenset[str]] = frozenset(
    frozenset((a, b)) for a, bs in _ADJACENT_RAW.items() for b in bs
)

# Section 3: candidate title rules, most specific first. Leadership/manager
# titles come before individual-contributor titles; "in test" before
# "software engineer"; ML before generic engineer.
_W = r"(?:^|(?<=[^a-z0-9]))"
_E = r"(?=$|[^a-z0-9])"


def _rx(*phrases: str) -> re.Pattern[str]:
    return re.compile(_W + "(?:" + "|".join(phrases) + ")" + _E)


_ROLE_WORD = r"(?:engineer|developer)"
_LEAD = r" (?:team |tech |technical )?lead"  # "QA Lead", "Backend Tech Lead"
_TITLE_RULES: tuple[tuple[re.Pattern[str], str], ...] = (
    # Engineering leadership
    (_rx(r"engineering manager", r"manager,? (?:of )?(?:software )?engineering",
         r"(?:head|director|vp|vice president) of (?:software )?engineering",
         r"vp,? engineering", r"engineering director", r"director,? engineering"), ENG_MGMT),
    # Product
    (_rx(r"product manager", r"product owner", r"(?:head|director|vp|vice president) of product",
         r"product lead", r"group product manager"), PRODUCT),
    # Marketing before design/sales so "product marketing manager" stays Marketing
    (_rx(r"product marketing", r"performance marketing", r"growth marketing", r"content marketing",
         r"brand marketing", r"digital marketing", r"marketing (?:manager|lead|director|specialist|executive|associate|analyst)",
         r"(?:head|director|vp|vice president) of marketing", r"vp,? marketing", r"cmo"), MARKETING),
    # Other managers/leaders before IC titles
    (_rx(r"sales (?:manager|director|lead|representative|executive)", r"(?:head|director|vp|vice president) of sales",
         r"vp,? sales", r"account executive", r"business development", r"sales development representative",
         r"sdr", r"bdr", r"inside sales"), SALES),
    (_rx(r"customer success", r"client success", r"account manager", r"key account manager",
         r"implementation (?:manager|specialist|consultant|lead)"), CUSTOMER),
    (_rx(r"operations manager", r"business operations", r"bizops", r"(?:head|director|vp|vice president) of operations",
         r"chief of staff", r"(?:technical )?program manager"), OPERATIONS),
    (_rx(r"recruiter", r"talent acquisition", r"talent partner", r"people partner", r"hr manager",
         r"hr business partner", r"hrbp", r"human resources", r"people operations", r"head of people"), PEOPLE),
    (_rx(r"accountant", r"financial analyst", r"fp&a", r"financial controller", r"controller",
         r"finance manager", r"(?:head|director|vp) of finance", r"accounting manager"), FINANCE),
    # Data / ML before generic engineering
    (_rx(r"machine learning engineer", r"ml engineer", r"applied scientist", r"data scientist",
         r"machine learning scientist", r"(?:data science|machine learning|ml|ai)" + _LEAD), DATA_SCIENCE),
    (_rx(r"analytics engineer", r"data engineer", r"etl developer", r"etl engineer",
         r"(?:data engineering|etl|data platform)" + _LEAD), DATA_ENG),
    (_rx(r"data analyst", r"bi analyst", r"business intelligence (?:analyst|developer|engineer)",
         r"reporting analyst", r"analytics analyst", r"(?:data analytics|analytics|bi|business intelligence)" + _LEAD),
     ANALYTICS),
    # Security and QA before software engineer
    (_rx(r"security engineer", r"application security", r"cloud security", r"appsec", r"security architect",
         r"security" + _LEAD), SECURITY),
    (_rx(r"qa engineer", r"qa analyst", r"quality assurance", r"sdet", r"test engineer", r"test automation",
         r"software (?:development )?engineer in test", r"lead qa", r"(?:qa|software|manual|automation) tester",
         r"(?:qa|test|testing|test automation|qa automation|automation testing)" + _LEAD,
         r"(?:qa|test|testing) manager", r"(?:tech|technical|team) lead,? (?:-|–|of|for)? ?(?:qa|testing)"), QA),
    # Infrastructure
    (_rx(r"devops", r"site reliability", r"sre", r"platform engineer", r"cloud engineer",
         r"infrastructure engineer", r"(?:platform|cloud|infrastructure)" + _LEAD), INFRA),
    # Software. Language- and framework-named titles ("Python Developer",
    # "Java Developer", "React Developer", "SDE II") are how most software
    # engineers in India title themselves; without them their function read as
    # unknown and no one with such a title could be recommended (D18 extension,
    # decision D22).
    (_rx(r"software " + _ROLE_WORD, r"software development engineer", r"software programmer",
         r"(?:back[- ]?end|front[- ]?end|full[- ]?stack|mobile|ios|android|web|application|applications) " + _ROLE_WORD,
         r"(?:python|java|javascript|typescript|golang|go|ruby|rails|ruby on rails|php|\.net|dot ?net|c#|c\+\+|"
         r"node(?:\.?js)?|react(?: native)?|angular|vue(?:\.?js)?|django|flask|spring(?: boot)?|scala|kotlin|swift|"
         r"flutter|rust|elixir|laravel) " + _ROLE_WORD,
         r"sde(?:[ -]?(?:i{1,3}|[1-3]))?", r"member of technical staff", r"mts",
         # D58: a bare "Developer" or "Programmer" title is software work ("Business Developer" is not bare).
         r"^(?:(?:senior|sr\.?|junior|jr\.?|lead|principal|staff|associate|trainee) )?(?:developer|programmer)(?: analyst)?$",
         r"(?:software|back[- ]?end|front[- ]?end|full[- ]?stack|mobile|ios|android|web|application|python|java|javascript|"
         r"typescript|golang|php|\.net|node(?:\.?js)?|react(?: native)?|angular)(?: development| engineering)?" + _LEAD),
     SOFTWARE),
    # Design
    (_rx(r"product designer", r"ux designer", r"ui designer", r"ui/ux designer", r"ux/ui designer",
         r"interaction designer", r"(?:head|director|vp) of design", r"(?:product |ux |ui |ui/ux )?design" + _LEAD),
     PRODUCT_DESIGN),
    (_rx(r"graphic designer", r"visual designer", r"brand designer", r"illustrator"), VISUAL_DESIGN),
)
_SYSTEMS_ENGINEER = _rx(r"systems engineer")
_SOFTWARE_QUALIFIER = _rx(r"cloud", r"platform", r"linux", r"software")
_ENGINEERING_LEAD = _rx(r"engineering lead")
# A bare "Technical Lead" leads software work, unless it names another field.
_TECH_LEAD = _rx(r"(?:tech|technical) lead")
_OTHER_FIELD = _rx(r"network", r"support", r"hardware", r"mechanical", r"electrical", r"civil", r"sap", r"data", r"service desk")
# A course or college project is not a job held.
_NOT_A_JOB = _rx(r"(?:course|academic|college|capstone|personal|class) project")


def _norm(text: str | None) -> str:
    return re.sub(r"\s+", " ", (text or "").strip()).lower()


def canonical_function(label: str | None) -> str | None:
    """Map a stored or model-written function label onto the closed list. None = UNKNOWN."""
    norm = _norm(label)
    if not norm or norm in ("unknown", "none", "null"):
        return None
    if norm in _SYNONYMS:
        return _SYNONYMS[norm]
    # A role written as a title ("Senior Backend Engineer") still maps.
    return classify_title(label)


def classify_title(title: str | None) -> str | None:
    """Map a job title onto the closed list, most specific rule first. None = UNKNOWN."""
    norm = _norm(title)
    if not norm:
        return None
    if _NOT_A_JOB.search(norm):
        return None
    for pattern, function in _TITLE_RULES:
        if pattern.search(norm):
            return function
    if _SYSTEMS_ENGINEER.search(norm) and _SOFTWARE_QUALIFIER.search(norm):
        return INFRA
    if _ENGINEERING_LEAD.search(norm):
        return ENG_MGMT
    if _TECH_LEAD.search(norm) and not _OTHER_FIELD.search(norm):
        return SOFTWARE
    return None


class Relationship(StrEnum):
    MATCH = "match"
    ADJACENT = "adjacent"
    DIFFERENT = "different"
    UNKNOWN = "unknown"


def relationship(a: str | None, b: str | None) -> Relationship:
    if not a or not b:
        return Relationship.UNKNOWN
    if a == b:
        return Relationship.MATCH
    if frozenset((a, b)) in ADJACENT:
        return Relationship.ADJACENT
    return Relationship.DIFFERENT


@dataclass(frozen=True)
class CandidateFunction:
    """The candidate's function from verified titles only."""

    function: str | None  # set only when every mapped title agrees
    functions: tuple[str, ...]  # distinct mapped functions, in title order
    mixed: bool  # titles map to different functions (career changer) -> UNCERTAIN

    @property
    def label(self) -> str:
        if self.mixed:
            return "Mixed (" + "; ".join(self.functions) + ")"
        return self.function or "UNKNOWN"


def candidate_function_from_titles(titles: list[str | None]) -> CandidateFunction:
    return combine_functions([classify_title(t) if t else None for t in titles])


def combine_functions(functions: list[str | None]) -> CandidateFunction:
    """Combine already-mapped functions (one per verified title)."""
    seen: list[str] = []
    for f in functions:
        if f and f not in seen:
            seen.append(f)
    if not seen:
        return CandidateFunction(function=None, functions=(), mixed=False)
    if len(seen) == 1:
        return CandidateFunction(function=seen[0], functions=(seen[0],), mixed=False)
    return CandidateFunction(function=None, functions=tuple(seen), mixed=True)


def understand_prompt_list() -> str:
    """The closed list, as shown to the role-understanding step."""
    return "\n".join(f"- {f}" for f in FUNCTIONS)

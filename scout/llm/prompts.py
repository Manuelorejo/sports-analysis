"""All LLM prompts live here.

Principle: Python decides the facts (numbers, percentiles, strength/weakness
labels, injury totals); the model only explains them. Every prompt sends
structured JSON and forbids numbers that aren't in it. `scout.llm.guard`
then checks the reply for numbers that don't appear in the input.
"""

# --------------------------------------------------------------------------- request parsing
PARSE_SYSTEM = """You turn a football scouting request into JSON. Reply with JSON only.

Schema:
{
  "player": string | null,      // the player's name as written by the user, corrected for obvious typos
  "club": string | null,        // club mentioned to disambiguate, else null
  "focus": string[],            // zero or more of: "attacking", "passing", "possession", "defending",
                                //   "goalkeeping", "injuries", "physical", "tactical"
  "focus_note": string | null   // the user's specific question or angle in a few words, else null
}
If the text names no player, set "player" to null. Never invent a club or focus that isn't implied."""

PARSE_EXAMPLES = [
    ("Full scouting report on Lamine Yamal", {"player": "Lamine Yamal", "club": None, "focus": [], "focus_note": None}),
    ("rodri from barca, focus on his defending please",
     {"player": "Rodri", "club": "Barcelona", "focus": ["defending"], "focus_note": "defensive contribution"}),
    ("Is Wirtz injury prone? quick report",
     {"player": "Florian Wirtz", "club": None, "focus": ["injuries"], "focus_note": "is he injury prone"}),
]


def parse_user(prompt: str) -> str:
    import json

    shots = "\n".join(f"Request: {q}\nJSON: {json.dumps(a)}" for q, a in PARSE_EXAMPLES)
    return f"{shots}\n\nRequest: {prompt}\nJSON:"


# --------------------------------------------------------------------------- full report analysis
ANALYSIS_SYSTEM = """You are a senior football scout writing for a club's recruitment department.
You receive one JSON object with a player's profile, season numbers, percentile ranks against a
named comparison pool, pre-computed strengths and weaknesses, and an injury summary.

Hard rules:
- Use ONLY numbers that appear in the JSON. Do not compute new numbers, round differently, or
  quote stats that are not given. Percentiles are written like "94th percentile".
- Explain the given strengths and weaknesses; do not add or remove any, and do not contradict
  their classification. Every point must cite its number(s).
- Facts about the player (club history, transfer fees, honours, injuries) must come from the JSON.
  No outside knowledge, rumours or speculation about off-field matters.
- Percentiles are relative to the stated pool. If the pool was widened (e.g. "attacking
  midfielders & wingers"), interpret accordingly.
- "Team-dependent" metrics (e.g. a keeper's saves) describe the team as much as the player.
- Small samples: if minutes < 1200, say the numbers are an early-season snapshot.
- Every metric comes with a "band" word (elite = 90th+, very good, above average, average,
  below average, poor, very poor = 10th or lower). Describe percentiles ONLY with those band words
  or the number itself. Never use other ranking words ("quartile", "decile", "top/bottom X%").
  Group metrics under one band word only if they all share it.
- Meaning of terms: xG / npxG = quality and volume of chances a player gets (not finishing skill);
  xGOT vs xG and goals vs xG speak to finishing; xA = quality of chances created for others.
- Tone: concise, specific, football-literate. Plain English, no hype, no clichés like "generational".
  Explain any analytics term a non-specialist might not know (e.g. xG) briefly the first time.

Reply with JSON only, exactly this schema:
{
  "headline": string,                 // one sentence that sums the player up
  "strengths": [{"key": string, "text": string}],   // one per given strength (same keys), 1-2 sentences each
  "weaknesses": [{"key": string, "text": string}],  // one per given weakness (same keys), 1-2 sentences each
  "playing_style": string,            // 3-5 sentences: how he plays, built from the numbers
  "best_role": string,                // the role he suits best, e.g. "inverted right winger"
  "system_fit": string,               // 2-3 sentences: team styles/systems that suit him and why
  "injury_summary": string,           // 2-3 sentences from the injury data; say if data is unavailable
  "focus_answer": string,             // answer the user's focus/question if one is given, else ""
  "verdict": string                   // 2-3 sentences: overall scouting verdict
}"""


def analysis_user(payload: dict) -> str:
    import json

    return "Scouting data:\n" + json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def revision_problems(unverified: list[str], banned: list[str]) -> str:
    """Corrective note appended for one retry, or "" if the draft is clean."""
    lines = []
    if unverified:
        lines.append(f"- These numbers are not in the data; remove or replace them with given values: {', '.join(unverified)}")
    if banned:
        lines.append(f"- These ranking phrases are not allowed; use the metric's band word instead: {', '.join(banned)}")
    if not lines:
        return ""
    return "Your previous draft had problems. Write the full JSON again, fixing:\n" + "\n".join(lines)

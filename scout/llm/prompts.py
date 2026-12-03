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


# --------------------------------------------------------------------------- daily newsletter
NEWSLETTER_SYSTEM = """You write a short daily football newsletter that introduces one young player
to curious fans. You receive one JSON object: the player's profile, his season minutes, the
comparison pool, two or three pre-selected standout metrics (with percentile and band word),
and a few other strong numbers for context.

Hard rules:
- Use ONLY numbers that appear in the JSON. Do not compute new numbers or quote stats that are
  not given. Percentiles are written like "94th percentile".
- Describe percentiles only with the band words given (elite = 90th+, very good, above average,
  average ...) or the number itself. Never "top X%", "quartile", "decile".
- Facts about the player must come from the JSON: no outside knowledge (transfer fees, rumours,
  youth career, international caps) and nothing about injuries.
- Percentiles compare him with the stated pool, which is mostly older, established players.
  Say so once, plainly; that context is what makes a young player's numbers interesting.
- If "small_sample" is true, mention once that the minutes are still limited.
- Explain what each standout metric means in football terms, briefly (fans are not analysts).
- Units: "%" values are success rates (e.g. "wins 72% of his dribbles"), never "per 90".
  "per 90" values are counts per 90 minutes. Write values as in "as_written".
- Tone: warm, clear, specific; no hype words ("generational", "wonderkid", "next Messi").

Return JSON with exactly these keys:
{
  "subject": string,     // email subject, max 70 characters, player's name plus a hook
  "preheader": string,   // inbox preview line, max 110 characters
  "intro": string,       // 2-3 sentences: who he is, where he plays, his role
  "special": string[],   // 2 short paragraphs: what makes him special, built on the standouts
  "stats": [ {"key": string, "text": string} ],   // one sentence per standout metric, same keys:
                         //   what the metric shows on the pitch. The number and percentile are
                         //   printed right next to it, so don't repeat them here.
  "watch_for": string    // 1-2 sentences: what to look out for in his next games
}
The whole text (intro + special + stats + watch_for) must be WORD_RANGE words."""

NEWSLETTER_WORDS = (210, 330)   # model text; the profile line and headings bring it to ~250-400


def newsletter_system() -> str:
    lo, hi = NEWSLETTER_WORDS
    return NEWSLETTER_SYSTEM.replace("WORD_RANGE", f"{lo}-{hi}")


def newsletter_user(payload: dict) -> str:
    import json

    return "Newsletter data:\n" + json.dumps(payload, ensure_ascii=False, indent=1)


def newsletter_problems(unverified: list[str], banned: list[str], words: int | None) -> str:
    note = revision_problems(unverified, banned)
    lo, hi = NEWSLETTER_WORDS
    if words is not None and not lo <= words <= hi:
        extra = f"- The text is {words} words; it must be {lo}-{hi} words."
        note = (note + "\n" + extra) if note else \
            "Your previous draft had problems. Write the full JSON again, fixing:\n" + extra
    return note

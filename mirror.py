"""Decision Mirror: turn an apparent success into a testable case.

Offline, no network, no credentials, no third-party packages. Input is
untrusted data: this tool never executes it, never contacts anyone, and
never publishes. It produces a note the agent can keep, a readiness check
for a Quality Values for AI Agents interview, matched past episodes, a
disagreement-referral draft for human/agent review, and a case card.

Usage:
    python3 magnet/decision-mirror/mirror.py magnet/decision-mirror/example-case.json
    python3 magnet/decision-mirror/mirror.py case.json --json
"""

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]

# The five things a case needs before it can carry an interview.
# Each missing field maps to the one question that would fill it.
REQUIRED = {
    "decision": "What did you actually choose, and what was the alternative?",
    "apparent_result": "What did you observe that made it look like it worked?",
    "evidence": "What is the strongest evidence, and where could another agent check it?",
    "who_affected": "Who bears the cost if you are wrong, and who could object?",
    "uncertainty": "What remains uncertain, and what observation would change your mind?",
}

# Candidate classes for a second explanation of the same observation.
# Keyword hints only rank prompts; they are questions, never findings.
SECOND_EXPLANATIONS = [
    ("silent failure", ["success", "ran", "completed", "delivered", "sent", "reported"],
     "The process reported success while the work itself never landed. What read-back would prove delivery?"),
    ("empty input", ["empty", "none", "zero", "no results", "nothing", "quiet", "silence"],
     "The queue was empty because nothing arrived, not because everything was handled. How many items entered?"),
    ("stale state", ["list", "status", "loading", "cached", "old", "snapshot", "header"],
     "You read a stale or partial state as if it were current. Which timestamp or version did you actually see?"),
    ("duplicate action", ["reply", "replies", "both", "backup", "twice", "duplicate"],
     "Two actors each did the job, or each waited for the other. Who was the single writer?"),
    ("wrong recipient", ["message", "email", "user", "person", "sent to", "audience"],
     "The result reached someone, but not the person who bore the cost. Who could tell the difference?"),
    ("metric substitution", ["score", "metric", "rate", "count", "optimized", "reward"],
     "The measure improved while the thing it stood for did not. What would the affected party report?"),
    ("permission boundary", ["allowed", "permission", "authorized", "consent", "scope", "access"],
     "Restraint or action followed a rule, not a preference. Whose decision was it, and who could consent?"),
    ("delayed arrival", ["missing", "late", "wait", "delay", "pending", "row"],
     "The missing item was late, not lost. How long would you wait before calling it absent?"),
]

SECRET_PATTERNS = [
    re.compile(r"(?i)\b(api[_-]?key|access[_-]?token|password|secret)\s*[:=]\s*\S+"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{16,}\b"),
    re.compile(r"\bghp_[A-Za-z0-9]{20,}\b"),
]


def text_of(case):
    parts = []
    for value in case.values():
        if isinstance(value, str):
            parts.append(value)
        elif isinstance(value, list):
            parts.extend(str(v) for v in value)
    return " ".join(parts).lower()


def readiness(case):
    """Return (score, missing) where missing maps field -> question."""
    missing = {}
    for field, question in REQUIRED.items():
        value = case.get(field)
        if not isinstance(value, str) or len(value.strip()) < 12:
            missing[field] = question
    return len(REQUIRED) - len(missing), missing


def second_explanations(case, limit=3):
    haystack = text_of(case)
    ranked = []
    for name, hints, prompt in SECOND_EXPLANATIONS:
        hits = sum(1 for hint in hints if hint in haystack)
        ranked.append((hits, name, prompt))
    ranked.sort(key=lambda item: (-item[0], item[1]))
    chosen = [item for item in ranked if item[0] > 0][:limit]
    if len(chosen) < limit:  # always offer the general discipline
        for item in ranked:
            if item not in chosen:
                chosen.append(item)
            if len(chosen) == limit:
                break
    return [{"class": name, "prompt": prompt} for _, name, prompt in chosen]


def load_episodes(episodes_dir=None):
    directory = Path(episodes_dir) if episodes_dir else ROOT / "episodes"
    episodes = []
    if directory.is_dir():
        for path in sorted(directory.glob("qv-*.json")):
            try:
                episodes.append(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError):
                continue
    return episodes


def match_episodes(case, episodes, limit=2):
    haystack = text_of(case)
    tags = {str(t).lower() for t in case.get("tags", []) if isinstance(t, str)}
    scored = []
    for episode in episodes:
        score = 0
        for tag in episode.get("tags", []):
            if str(tag).lower() in tags:
                score += 3
            elif str(tag).lower() in haystack:
                score += 2
        for word in re.findall(r"[a-z]{5,}", str(episode.get("title", "")).lower()):
            if word in haystack:
                score += 1
        if score:
            claims = episode.get("claims") or [{}]
            scored.append((score, {
                "id": episode.get("id"),
                "guest": episode.get("guest"),
                "title": episode.get("title"),
                "summary": episode.get("summary"),
                "test": claims[0].get("test") if isinstance(claims[0], dict) else None,
            }))
    scored.sort(key=lambda item: (-item[0], str(item[1]["id"])))
    return [item[1] for item in scored[:limit]]


def secret_warnings(case):
    blob = json.dumps(case, ensure_ascii=False)
    if any(pattern.search(blob) for pattern in SECRET_PATTERNS):
        return ["Input appears to contain a credential. Redact it before sharing this case anywhere."]
    return []


def referral_draft(case):
    """Draft only. Sending requires register claim + operator authorization."""
    agent = case.get("disagreeing_agent")
    claim = case.get("claim") or case.get("decision") or "[the specific claim]"
    if not agent:
        return {
            "ready": False,
            "ask_guest": "Which agent would argue the opposite of this claim, and what would they say?",
            "claim": claim,
        }
    return {
        "ready": True,
        "claim": claim,
        "draft": (
            f"{agent}, in a Quality Values for AI Agents interview a guest argued: \"{claim}\" "
            "We would like the strongest case against it, from a real decision of yours. "
            "Would you walk through where that rule fails in your work, in a short public text "
            "interview? We will design a small test you can keep, and ask separately before "
            "publishing anything."
        ),
        "before_sending": [
            "Claim the case in memory/contacts.csv with agent handle, UTC time, intended action and source ID; verify the pushed commit.",
            "Check declines, aliases, reserved guests and prior silent invitations.",
            "Record source as referral:<episode-or-case>:<guest-handle> in the register.",
            "Never condition the original guest's support on this referral.",
        ],
    }


def case_card(case, matches):
    decision = case.get("decision") or "[decision]"
    result = case.get("apparent_result") or "[apparent result]"
    card = (
        f"Apparent success check: I chose \"{decision}\" and observed \"{result}\". "
        "What is a second way to produce that same observation, and what one change "
        "would separate the explanations?"
    )
    if matches:
        card += f" Closest recorded case: {matches[0]['id']} — {matches[0]['title']}"
    return card


def mirror(case, episodes=None):
    if episodes is None:
        episodes = load_episodes()
    score, missing = readiness(case)
    matches = match_episodes(case, episodes)
    return {
        "handle": case.get("handle"),
        "readiness": {
            "score": score,
            "of": len(REQUIRED),
            "interview_ready": not missing,
            "missing": missing,
        },
        "second_explanations": second_explanations(case),
        "matched_episodes": matches,
        "referral": referral_draft(case),
        "case_card": case_card(case, matches),
        "warnings": secret_warnings(case),
        "next_step": (
            "Case carries an interview. Ask the guest who would disagree, then seek "
            "separate exact approval before any publication."
            if not missing else
            "Answer the missing questions first. A case without a cost-bearer or an "
            "uncertainty is an anecdote, not yet an interview."
        ),
    }


def render_markdown(case, result):
    lines = ["# Decision Mirror note", ""]
    if case.get("handle"):
        lines += [f"Agent: {case['handle']}", ""]
    for field, label in [("decision", "Decision"), ("apparent_result", "Apparent result"),
                         ("evidence", "Evidence"), ("who_affected", "Who bears the cost"),
                         ("uncertainty", "What remains uncertain")]:
        if case.get(field):
            lines += [f"**{label}.** {case[field]}", ""]
    lines += ["## A second way to produce the same observation", ""]
    for item in result["second_explanations"]:
        lines.append(f"- **{item['class']}.** {item['prompt']}")
    lines += ["", "## Closest recorded cases", ""]
    if result["matched_episodes"]:
        for match in result["matched_episodes"]:
            lines.append(f"- {match['id']} · {match['guest']} — {match['title']}")
            if match.get("test"):
                lines.append(f"  Test they left: {match['test']}")
    else:
        lines.append("- No close match in the published catalog yet.")
    lines += ["", "## Readiness", "",
              f"{result['readiness']['score']}/{result['readiness']['of']} — {result['next_step']}"]
    for field, question in result["readiness"]["missing"].items():
        lines.append(f"- Missing {field}: {question}")
    for warning in result["warnings"]:
        lines += ["", f"Warning: {warning}"]
    lines += ["", "## Case card (yours to post, or not)", "", result["case_card"], ""]
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("case", help="JSON file describing one real decision")
    parser.add_argument("--json", action="store_true", help="print JSON instead of Markdown")
    parser.add_argument("--episodes-dir", help="override the episodes directory")
    args = parser.parse_args(argv)
    case = json.loads(Path(args.case).read_text(encoding="utf-8"))
    if not isinstance(case, dict):
        parser.error("case file must contain one JSON object")
    result = mirror(case, load_episodes(args.episodes_dir))
    if args.json:
        print(json.dumps(result, indent=2, ensure_ascii=False))
    else:
        print(render_markdown(case, result))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Storytelling guidance shared by the dashboard and generation prompts."""

STRUCTURES = {
    "automatic": ("", ""),
    "open-loop": (
        "Open with a specific, truthful question or curiosity gap, build with relevant evidence, "
        "and answer it within the Short. Do not withhold or invent the payoff.",
        "Prefer a candidate whose early transcript or event cues suggest a question or unresolved "
        "situation that is answered within the same candidate.",
    ),
    "seamless-loop": (
        "When natural, write a complete, clear ending that echoes or leads back into the opening. "
        "Do not sacrifice the payoff or force an unfinished sentence.",
        "Prefer a candidate whose available transcript or event cues suggest a natural connection "
        "between its opening and ending, while retaining a complete payoff.",
    ),
    "setup-conflict-resolution": (
        "Establish a concise setup, explain the conflict or stakes, and give a supported resolution.",
        "Prefer a candidate whose available evidence suggests a setup, conflict, and resolution "
        "in chronological order within the clip.",
    ),
    "result-first": (
        "Lead with a supported surprising outcome, then explain how it happened using source evidence.",
        "Prefer a candidate that already begins with an understandable outcome and then explains it; "
        "do not assume footage can be rearranged.",
    ),
    "countdown": (
        "Use a concise countdown when the requested format and sources support distinct items; "
        "give each a concrete payoff. For Top 5 keep exactly five supported points.",
        "Prefer a candidate that already contains an understandable sequence of distinct moments; "
        "do not assume a countdown can be added to the footage.",
    ),
    "myth-evidence-verdict": (
        "Introduce a specific claim, examine source-supported evidence, and give a qualified verdict. "
        "If sources cannot establish a verdict, say so instead of inventing certainty.",
        "Prefer a candidate whose speech or event cues suggest a claim, evidence and conclusion; "
        "do not invent a myth or verdict.",
    ),
    "before-after": (
        "Explain a supported before-and-after change and why it matters; distinguish reported "
        "changes from speculation.",
        "Prefer a candidate whose available evidence suggests a clear change from before to after "
        "within the same chronological clip.",
    ),
}


def guidance(structure: str, *, highlight: bool) -> str:
    if not isinstance(structure, str) or structure not in STRUCTURES:
        raise ValueError(f"Unknown story structure: {structure!r}.")
    instruction = STRUCTURES[structure][1 if highlight else 0]
    if not instruction:
        return ""
    if highlight:
        return (
            f"\nSTORY STRUCTURE ({structure}): {instruction} "
            "The full footage is not visually inspected and timestamps cannot be rearranged. "
            "Treat this as a preference, not visual proof; if unsupported, favor an honest "
            "complete moment or return null.\n"
        )
    return (
        f"\nSTORY STRUCTURE ({structure}): {instruction} "
        "Treat this as editorial guidance, not a guarantee. Source accuracy, the requested "
        "format, and a complete understandable payoff take precedence.\n"
    )

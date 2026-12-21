"""Build the reference-picture prompt for Meshy's text_to_image from style.txt.

    python prompt.py --kind prop --subject "a dented metal oil barrel"
    python prompt.py --kind character --subject "a friendly sheet ghost wearing a red sweatband"

Prints the prompt. Pass it unchanged to mcp__meshy__text_to_image.
"""
from __future__ import annotations

import argparse

from common import SKILL, PipelineError, gamekit, run_main


def build(kind: str, subject: str) -> str:
    path = gamekit.skill_file(SKILL, "style.txt")
    if not path.exists():
        raise PipelineError(f"Style file missing: {path}", "Restore style.txt in .claude/game/meshy-asset/ or reinstall the kit.")
    sections: dict[str, list[str]] = {}
    current = None
    for line in path.read_text(encoding="utf-8").splitlines():
        s = line.strip()
        if not s or s.startswith("#"):
            continue
        if s.startswith("[") and s.endswith("]"):
            current = s[1:-1]
            sections[current] = []
        elif current:
            sections[current].append(s)
    if kind not in sections:
        raise PipelineError(f"style.txt has no [{kind}] section.", "Add it back; see the comment at the top of style.txt.")
    text = " ".join(sections[kind])
    if "{subject}" not in text:
        raise PipelineError(f"The [{kind}] section of style.txt has no {{subject}} placeholder.", "Add {subject} where the object goes.")
    return text.replace("{subject}", subject.strip().rstrip("."))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--kind", choices=("prop", "character"), required=True)
    ap.add_argument("--subject", required=True)
    a = ap.parse_args()
    print(build(a.kind, a.subject))


if __name__ == "__main__":
    run_main(main)

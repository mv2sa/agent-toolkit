"""Offline guard against reintroducing copyable examples into the UI checklist."""

import re
from pathlib import Path


# A straight quote after a letter or digit can be a possessive or contraction.
# Allow Markdown emphasis markers on either side of a quoted label.
QUOTED_LABEL = re.compile(r"(?:^|[\W_])'.+?'(?=$|[\W_])|‘.+?’|«.+?»|‹.+?›", re.DOTALL)


def check_body(body: str) -> None:
    text = re.sub(r"^[1-6]\. ", "", body, flags=re.MULTILINE)
    if QUOTED_LABEL.search(text) or re.search(
        r"""[\d"“”`]|\w+\.\w+|back up now|click here|items selected|overwrite these""", text, re.I
    ):
        raise ValueError("Remove sample values, quoted UI text and example actions from the checklist")


if __name__ == "__main__":
    skill = Path(__file__).resolve().parents[1] / "SKILL.md"
    check_body(skill.read_text(encoding="utf-8").split("\n---\n", 1)[1])

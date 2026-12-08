"""Every prompt a model is sent lives in this folder as a .md file; README.md
is the index. A file may open with a header between two "---" lines (what it
is for, who loads it, and for advice prompts where they sit in the graph). The
header is for people and for code: it is never sent to the model.
"""
from pathlib import Path

ROOT = Path(__file__).parent


def read(name: str) -> tuple[dict, str]:
    """A prompt file's header and its text. `name` is the path under this
    folder without ".md", e.g. "agent/rules"."""
    text = (ROOT / f"{name}.md").read_text(encoding="utf-8")
    header = {}
    if text.startswith("---\n"):
        top, _, text = text[4:].partition("\n---\n")
        for line in top.splitlines():
            key, _, value = line.partition(":")
            header[key.strip()] = value.strip()
    return header, text.strip("\n")


def load(*names: str) -> str:
    """The text of one prompt, or of several joined by an empty line."""
    return "\n\n".join(read(name)[1] for name in names)


def names(folder: str) -> list[str]:
    """Every prompt under a folder, as names `read` takes."""
    return sorted(str(p.relative_to(ROOT).with_suffix("")) for p in (ROOT / folder).rglob("*.md"))

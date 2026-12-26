"""Write the readable lines of an XHTML page: python extract_text.py PAGE TEXT SHORTEST."""

import sys
from html.parser import HTMLParser
from pathlib import Path


class Text(HTMLParser):
    """Collects the text outside tags."""

    def __init__(self) -> None:
        """Start with no text."""
        super().__init__()
        self.parts: list[str] = []

    def handle_data(self, data: str) -> None:
        """Keep one piece of text."""
        self.parts.append(data)


def extract(page: Path, text: Path, shortest: int) -> None:
    """Write every line of the page that has at least the given number of characters."""
    parser = Text()
    parser.feed(page.read_text(encoding="utf-8"))
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    kept = [line for line in lines if len(line) >= shortest]
    text.write_text("\n".join(kept) + "\n", encoding="utf-8", newline="\n")


if __name__ == "__main__":
    extract(Path(sys.argv[1]), Path(sys.argv[2]), int(sys.argv[3]))

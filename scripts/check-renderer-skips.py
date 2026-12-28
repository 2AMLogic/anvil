"""Pass through pytest -rfEs output and fail on renderer dependency skips."""

import re
import sys

# Match the reason only. A filename may name a renderer even when the
# test skipped for an unrelated reason. Module-level importorskip uses
# the same summary format as individual tests, often with an import name.
DEPENDENCY = re.compile(
    r"\b(xelatex|pdflatex|bibtex|tex ?live|pandoc|weasyprint|HTML/PDF engine|"
    r"poppler|pdfinfo|pdftoppm|pdftotext|marp|mmdc|mermaid|chrome|chromium|"
    r"uv|pyfakefs|PIL|Pillow|numpy|matplotlib|jsonschema|jinja2|STIX Two|"
    r"auto_shrink|image_lint|deck_imagegen)\b",
    re.IGNORECASE,
)


def main() -> int:
    unexpected = []
    for line in sys.stdin:
        sys.stdout.write(line)
        if line.startswith("SKIPPED [") and DEPENDENCY.search(line.partition(": ")[2]):
            unexpected.append(line)

    if unexpected:
        print("Tests skipped despite installed dependencies:", file=sys.stderr)
        sys.stderr.writelines(unexpected)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

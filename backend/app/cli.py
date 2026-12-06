"""Command-line helpers.

``python -m app.cli validate [DIR]`` checks a semantic models folder the same way
Caliper does before a version can go live. Run it in any Git CI to block bad
changes before they are merged.
"""

import argparse
import sys
from pathlib import Path

from app.core.errors import ModelValidationError
from app.semantic.validation import load_and_validate


def validate(directory: Path) -> int:
    if not directory.is_dir():
        print(f"error: {directory} is not a folder", file=sys.stderr)
        return 2
    files = {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in sorted(directory.rglob("*"))
        if path.is_file() and "__pycache__" not in path.parts
    }
    try:
        semantic = load_and_validate(files)
    except ModelValidationError as exc:
        print(f"invalid: {exc}", file=sys.stderr)
        return 1
    metrics = sum(len(model["model"].get("metrics", [])) for model in semantic.models.values())
    print(f"ok: {len(semantic.models)} model(s), {metrics} metric(s) are valid")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="caliper", description=__doc__.splitlines()[0])
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("validate", help="validate a semantic models folder")
    check.add_argument("directory", nargs="?", default="semantic_models", type=Path)
    args = parser.parse_args(argv)
    return validate(args.directory)


if __name__ == "__main__":
    raise SystemExit(main())

"""Allow running the CLI with ``python -m jumatune``."""

from .cli import main


if __name__ == "__main__":
    raise SystemExit(main())


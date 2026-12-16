"""Standalone open-application cover letters.

    PYTHONPATH=src python -m jobsearchagent.cover_letters --company laminar
"""

from __future__ import annotations

from .preparation.cover_letter import main


if __name__ == "__main__":
    raise SystemExit(main())

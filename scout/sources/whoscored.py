"""WhoScored: fallback profile source only (strong bot protection, needs Playwright).

Not implemented in stage 1: FotMob served every test player, so the fallback has
not been needed. If FotMob starts failing, this is where a Playwright-based
profile fetch would go. Until then it fails fast so callers degrade gracefully.
"""
from __future__ import annotations

from scout.sources.http import SourceError

SOURCE = "whoscored"


def get_profile(name: str):
    raise SourceError(SOURCE, "WhoScored fallback is not implemented (FotMob is the profile source)")

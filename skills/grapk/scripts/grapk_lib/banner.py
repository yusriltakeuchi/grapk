"""PyFiglet-powered welcome header and version/author banner for Grapk."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Dict, Optional

from . import __author__, __repo_url__, __version__
from .installer import FileDownloader, LOCKED_PYFIGLET_VERSION, ensure_pyfiglet_module
from .models import GrapkDependencyError, GrapkTransientError, GrapkValidationError

DEFAULT_BANNER_FONT = "slant"
_FONT_RE = re.compile(r"^[A-Za-z0-9_\-]{1,40}$")

_FALLBACK_SLANT_ART = (
    "   ______                 __\n"
    "  / ____/________ _____  / /__\n"
    " / / __/ ___/ __ `/ __ \\/ //_/\n"
    "/ /_/ / /  / /_/ / /_/ / ,<\n"
    "\\____/_/   \\__,_/ .___/_/|_|   \n"
    "               /_/"
)


def _validate_font(font: Optional[str]) -> str:
    candidate = (font or DEFAULT_BANNER_FONT).strip()
    if not _FONT_RE.match(candidate):
        raise GrapkValidationError(
            f"Invalid PyFiglet font name: {font!r}.",
            hint="Use a valid font identifier such as 'slant', 'standard', or 'small'.",
        )
    return candidate


def render_banner(
    *,
    font: Optional[str] = None,
    auto_install: bool = True,
    tools_root: Optional[Path] = None,
    downloader: Optional[FileDownloader] = None,
    allow_fallback: bool = True,
) -> Dict[str, Any]:
    """Render the Grapk PyFiglet header along with version, author, and repo URL."""
    chosen_font = _validate_font(font)
    pyfiglet_ver: Optional[str] = None
    rendered_with = "pyfiglet"

    try:
        pyfiglet_mod = ensure_pyfiglet_module(
            auto_install=auto_install,
            tools_root=tools_root,
            downloader=downloader,
        )
        pyfiglet_ver = str(getattr(pyfiglet_mod, "__version__", LOCKED_PYFIGLET_VERSION))
        raw_art = pyfiglet_mod.figlet_format("Grapk", font=chosen_font)
        art = "\n".join(line.rstrip() for line in raw_art.splitlines()).strip("\n")
    except (GrapkDependencyError, GrapkTransientError):
        if not allow_fallback:
            raise
        art = _FALLBACK_SLANT_ART
        rendered_with = "fallback"
    except Exception as exc:
        if exc.__class__.__name__ == "FontNotFound":
            raise GrapkValidationError(
                f"PyFiglet font {chosen_font!r} was not found.",
                hint="Try the default 'slant' font or another installed PyFiglet font.",
            ) from exc
        if not allow_fallback:
            raise
        art = _FALLBACK_SLANT_ART
        rendered_with = "fallback"

    tagline = f"Grapk v{__version__} | Universal APK Grabber | Author: {__author__}"
    repo_line = f"Repo: {__repo_url__}"
    banner = f"{art}\n{tagline}\n{repo_line}"

    return {
        "app": "Grapk",
        "version": __version__,
        "author": __author__,
        "repo_url": __repo_url__,
        "font": chosen_font,
        "rendered_with": rendered_with,
        "pyfiglet_version": pyfiglet_ver,
        "art": art,
        "tagline": tagline,
        "banner": banner,
    }

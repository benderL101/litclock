"""Which typefaces can be used on this machine.

Gelasio ships in fonts/. The others come from Raspberry Pi OS packages, which
install.sh installs. To add your own, put files named like these in fonts/
(or fonts/custom/) and they appear in the menus by themselves:

    MyFont-Regular.ttf   MyFont-Bold.ttf   MyFont-Italic.ttf (optional)
"""
from __future__ import annotations

import logging
import os
import re
from functools import lru_cache

log = logging.getLogger("litclock.fonts")

BUNDLED_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "fonts")
SYSTEM_DIRS = ("/usr/share/fonts", "/usr/local/share/fonts", "/usr/share/texmf/fonts/opentype")
DEFAULT_FAMILY = "Gelasio"

# name shown in the menus -> (regular, bold, italic) file names
PACKAGED = {
    "DejaVu Serif": ("DejaVuSerif.ttf", "DejaVuSerif-Bold.ttf", "DejaVuSerif-Italic.ttf"),
    "DejaVu Sans": ("DejaVuSans.ttf", "DejaVuSans-Bold.ttf", "DejaVuSans-Oblique.ttf"),
    "Liberation Serif": ("LiberationSerif-Regular.ttf", "LiberationSerif-Bold.ttf", "LiberationSerif-Italic.ttf"),
    "Liberation Sans": ("LiberationSans-Regular.ttf", "LiberationSans-Bold.ttf", "LiberationSans-Italic.ttf"),
    "Typewriter": ("LiberationMono-Regular.ttf", "LiberationMono-Bold.ttf", "LiberationMono-Italic.ttf"),
    "Linux Libertine": ("LinLibertine_R.otf", "LinLibertine_RB.otf", "LinLibertine_RI.otf"),
    "Pagella (Palatino style)": ("texgyrepagella-regular.otf", "texgyrepagella-bold.otf", "texgyrepagella-italic.otf"),
    "Schoolbook": ("texgyreschola-regular.otf", "texgyreschola-bold.otf", "texgyreschola-italic.otf"),
    "Vollkorn": ("Vollkorn-Regular.ttf", "Vollkorn-Bold.ttf", "Vollkorn-Italic.ttf"),
    "Atkinson Hyperlegible": ("AtkinsonHyperlegible-Regular.otf", "AtkinsonHyperlegible-Bold.otf",
                              "AtkinsonHyperlegible-Italic.otf"),
    "Comic Neue": ("ComicNeue-Regular.otf", "ComicNeue-Bold.otf", "ComicNeue-Italic.otf"),
}


def _index(folders) -> dict:
    """file name -> full path, for every font file under the folders."""
    found = {}
    for folder in folders:
        for base, dirs, files in os.walk(folder):
            dirs.sort()
            for name in sorted(files):
                if name.lower().endswith((".ttf", ".otf")):
                    found.setdefault(name, os.path.join(base, name))
    return found


@lru_cache(maxsize=1)
def available() -> dict:
    """family name -> (regular, bold, italic) paths, in menu order."""
    bundled = _index([BUNDLED_DIR])
    families = {}
    for name, path in bundled.items():
        match = re.fullmatch(r"(.+)-Regular\.(ttf|otf)", name, re.IGNORECASE)
        if not match:
            continue
        stem, ext = match.group(1), match.group(2)
        bold = bundled.get(f"{stem}-Bold.{ext}")
        if bold:
            italic = bundled.get(f"{stem}-Italic.{ext}", path)
            families[stem.replace("_", " ")] = (path, bold, italic)

    system = _index(SYSTEM_DIRS)
    for family, (regular, bold, italic) in PACKAGED.items():
        if family not in families and regular in system and bold in system:
            families[family] = (system[regular], system[bold], system.get(italic, system[regular]))

    ordered = {}
    if DEFAULT_FAMILY in families:
        ordered[DEFAULT_FAMILY] = families.pop(DEFAULT_FAMILY)
    for family in sorted(families, key=str.lower):
        ordered[family] = families[family]
    return ordered


def refresh():
    available.cache_clear()
    resolve.cache_clear()


@lru_cache(maxsize=32)
def resolve(family: str) -> tuple:
    """The files for `family`, falling back to Gelasio if it is not installed."""
    families = available()
    if family in families:
        return families[family]
    log.warning("font %r is not installed; using %s", family, DEFAULT_FAMILY)
    return families[DEFAULT_FAMILY]

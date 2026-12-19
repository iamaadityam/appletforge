"""License guard-rails for code copied between repositories."""

from __future__ import annotations

PERMISSIVE = {
    "MIT", "MIT-0", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "Unlicense",
    "0BSD", "CC0-1.0", "Zlib", "BSL-1.0", "WTFPL", "PSF-2.0", "Python-2.0",
}  # fmt: skip
WEAK_COPYLEFT = {"MPL-2.0", "LGPL-2.1", "LGPL-3.0", "EPL-1.0", "EPL-2.0", "CDDL-1.0"}
STRONG_COPYLEFT = {"GPL-2.0", "GPL-3.0", "AGPL-3.0", "GPL-2.0-only", "GPL-3.0-only",
                   "GPL-2.0-or-later", "GPL-3.0-or-later", "AGPL-3.0-only", "AGPL-3.0-or-later",
                   "SSPL-1.0", "EUPL-1.2"}  # fmt: skip


def classify(spdx: str | None) -> str:
    if not spdx:
        return "none"
    if spdx in PERMISSIVE:
        return "permissive"
    if spdx in WEAK_COPYLEFT:
        return "weak-copyleft"
    if spdx in STRONG_COPYLEFT:
        return "strong-copyleft"
    return "other"


def license_warning(spdx: str | None) -> str | None:
    match classify(spdx):
        case "permissive":
            return None
        case "none":
            return (
                "Source repo declares no license: by default nobody may reuse its code. "
                "Treat this integration as a reference only, or ask the author."
            )
        case "weak-copyleft":
            return f"{spdx} is weak copyleft: modified files must stay under {spdx}."
        case "strong-copyleft":
            return (
                f"{spdx} is strong copyleft: your project would have to be released under "
                f"{spdx} too if you distribute it."
            )
        case _:
            return f"Check the terms of license {spdx} before shipping this code."

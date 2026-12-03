from __future__ import annotations

import re
from indic_transliteration import sanscript
from indic_transliteration.sanscript import transliterate


_DEVANAGARI_SPAN = re.compile(r"[\u0900-\u097f]+")
_VOWELS = set("aeiouAIU")


def _cleanup_itrans_for_hinglish(raw_roman: str) -> str:
    """Convert strict ITRANS tokens into natural, readable Roman Hinglish."""
    text = raw_roman
    replacements = (
        ("kSh", "ksh"),
        ("GY", "gy"),
        ("Ch", "chh"),
        ("Sh", "sh"),
        ("~N", "n"),
        ("~n", "n"),
        ("N^", "n"),
        (".N", "n"),
        (".n", "n"),
        (".m", "n"),
        (".Dh", "dh"),
        (".D", "d"),
        (".h", "h"),
        ("M", "n"),
        ("H", "h"),
        ("R^i", "ri"),
        ("RRi", "ri"),
        ("L^i", "li"),
        (".a", ""),
        ("^", ""),
        ("~", ""),
    )
    for src, dst in replacements:
        text = text.replace(src, dst)

    # Apply Hindi word-final inherent schwa deletion before lowercasing:
    # ITRANS encodes explicit 'ा' as uppercase 'A' and inherent schwa as lowercase 'a'.
    if len(text) >= 3 and text.endswith("a") and text[-2] not in _VOWELS:
        text = text[:-1]

    # Render non-final 'A' (ा) as 'aa' (e.g., 'bAta' -> 'baat', 'Aja' -> 'aaj'), final 'A' as 'a'
    if text.endswith("A"):
        text = text[:-1] + "a"
    text = text.replace("A", "aa")
    text = text.replace("I", "i").replace("U", "u")
    return text.lower()


def transliterate_devanagari_to_hinglish(text: str) -> str:
    """Transliterate Devanagari spans to Roman Hinglish while keeping English intact."""
    stripped = text.strip()
    if not stripped:
        return ""

    if not _DEVANAGARI_SPAN.search(text):
        return text

    def _replace_span(match: re.Match[str]) -> str:
        roman = transliterate(match.group(0), sanscript.DEVANAGARI, sanscript.ITRANS)
        return _cleanup_itrans_for_hinglish(roman)

    return _DEVANAGARI_SPAN.sub(_replace_span, text)

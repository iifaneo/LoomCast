"""Display-only translations. Persisted data and API responses remain canonical."""
from functools import lru_cache
import json
from pathlib import Path
import re

from .core.identifiers import localized_names

CATALOG_DIR = Path(__file__).resolve().parent / "assets" / "i18n"
LANGUAGES = ("en", "zh")


def preferred_language(saved, locale_name: str) -> str:
    if saved in LANGUAGES:
        return saved
    return "zh" if locale_name.lower().split("_")[0].split("-")[0] == "zh" else "en"


@lru_cache(maxsize=3)
def _catalog(name: str) -> dict[str, str]:
    return json.loads((CATALOG_DIR / name).read_text(encoding="utf-8"))


def label(text: str, language: str) -> str:
    if language != "zh" or not text:
        return text
    return _catalog("zh_ui.json").get(text, localized_names().get(text, text))


def display_name(key: str, language: str) -> str:
    """Human-readable model, lens, pen or group name. Landmark IDs stay usable in English."""
    if language == "en":
        return _catalog("en_names.json").get(key, key)
    return label(key, language)


def format_text(language: str, source: str, *values) -> str:
    template = _catalog("zh_messages.json").get(source, source) if language == "zh" else source
    return template.format(*values)


@lru_cache(maxsize=1)
def _patterns():
    """Match already formatted service errors, preferring the most specific text."""
    patterns = []
    for source, target in _catalog("zh_messages.json").items():
        parts = re.split(r"\{(\d+)\}", source)
        literals = parts[::2]
        slots = [int(n) for n in parts[1::2]]
        patterns.append((sum(map(len, literals)), literals, slots, target, source))
    return sorted(patterns, key=lambda row: -row[0])


def message(text: str, language: str, *, _depth: int = 0) -> str:
    """Localize only application messages. Keep interpolated names and paths verbatim."""
    if not text or language != "zh" or _depth > 3:
        return text
    static = _catalog("zh_ui.json").get(text)
    if static is not None:
        return static
    for _, literals, slots, target, source in _patterns():
        if not text.startswith(literals[0]) or not text.endswith(literals[-1]):
            continue
        offset = len(literals[0])
        values = {}
        for i, slot in enumerate(slots):
            sep = literals[i + 1]
            end = len(text) - len(sep) if i == len(slots) - 1 else text.find(sep, offset)
            if end < offset:
                break
            value = text[offset:end]
            if slot in values and values[slot] != value:
                break
            values[slot] = value
            offset = end + len(sep)
        else:
            if source == "View {0}" and not values[0].isdecimal():
                continue
            # Only translate known slots. Paths, notes and custom names are opaque.
            if source.startswith("View {0} ") or source.startswith("{0} already has a point"):
                for slot in values:
                    values[slot] = label(values[slot], language)
            elif source.startswith(("Keep existing ", "Marked ", "Isolated ", "Background · ",
                                    "Profile · ", "Default drag format · ", "{0} layer · ")):
                values[0] = label(values[0], language)
            if source.endswith((" failed. {0}", " failed · {0}")) or source.startswith(
                    ("Cannot load reference.", "Invalid crown settings.", "Validation failed.",
                     "Reference only ·", "Cannot apply preset.", "Cannot replace preset.")):
                values[0] = message(values[0], language, _depth=_depth + 1)
            elif source.startswith("Registration {0}"):
                values[2] = message(values[2], language, _depth=_depth + 1)
            return target.format(*(values[i] for i in range(len(values))))
    return text

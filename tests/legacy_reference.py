"""Adapt canonical fixtures to the separately installed reference engine."""
import re

from loomcast.core.identifiers import identifier, localized_names


def _convert(value, translate):
    if isinstance(value, list):
        return [_convert(item, translate) for item in value]
    if isinstance(value, dict):
        return {translate(key): _convert(item, translate) for key, item in value.items()}
    return translate(value) if isinstance(value, str) else value


def _old(label):
    names = localized_names()
    section = re.fullmatch(r"(Head|Neck)Section(\[\d+\])((?:Left|Right|Front|Back)End)", label)
    if section:
        form, index, end = section.groups()
        return names[form] + names["Section"] + index + names[end]
    base, bracket, suffix = label.partition("[")
    return names.get(base, base) + bracket + suffix


def legacy(data):
    return _convert(data, _old)


def canonical(data):
    return _convert(data, identifier)

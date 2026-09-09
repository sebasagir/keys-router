"""Permissive sheet tokenization, independent of tempo and output devices."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SheetEvent:
    keys: tuple[str, ...]
    separated: bool = False


def parse_sheet(text: str) -> tuple[SheetEvent, ...]:
    """Keep whitespace boundaries and chords; deliberately do not validate sheets.

    Whitespace within a chord is ignored. An unclosed group consumes the rest
    of the sheet, empty groups are ignored, and stray brackets are ignored.
    Other characters are passed through for the output device to interpret.
    """
    events: list[SheetEvent] = []
    gap = False
    index = 0
    while index < len(text):
        char = text[index]
        index += 1
        if char.isspace():
            gap = True
            continue
        if char == "]":
            continue
        if char == "[":
            end = text.find("]", index)
            if end < 0:
                end = len(text)
            keys = tuple(c for c in text[index:end] if not c.isspace() and c != "[")
            index = end + 1
        else:
            keys = (char,)
        if keys:
            events.append(SheetEvent(keys, bool(events) and gap))
            gap = False
    return tuple(events)

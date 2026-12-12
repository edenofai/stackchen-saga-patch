"""Battery readings for low-battery notifications.

Local writes text, so its model writes LEVEL_PLACEHOLDER for fill_battery_level() to replace with the measured level.
Realtime speaks its own audio, so the level goes into its prompt as words and says_level() checks the transcript."""

import re


LEVEL_PLACEHOLDER = "<battery_level>"
LEVEL_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen "
               "sixteen seventeen eighteen nineteen twenty").split()  # the firmware only asks at 20% or less
NUMBER_WORDS = "|".join([*LEVEL_WORDS, "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety",
                         "hundred", "thousand", "point", "minus", "negative"])
PERCENTAGE = re.compile(
    rf"(?<!\w)(-?\d+(?:[.,]\d+)*|(?:{NUMBER_WORDS})(?:[ -]+(?:and[ -]+)?(?:{NUMBER_WORDS}))*)"
    r"\s*(?:per ?cent\b|%)", re.IGNORECASE,
)
SENTENCE_END = re.compile(r"[!?\n]|\.(?!\d)")


def spell_level(level, text):
    return text.replace(LEVEL_PLACEHOLDER, f"{LEVEL_WORDS[level]} percent")


def fill_battery_level(level, line):
    opening = SENTENCE_END.split(line, maxsplit=1)[0]
    if line.count(LEVEL_PLACEHOLDER) != 1 or LEVEL_PLACEHOLDER not in opening or PERCENTAGE.search(opening):
        raise ValueError("Local reminder must use the battery placeholder once in the opening sentence")
    return spell_level(level, line)


def says_level(level, transcript):
    """Whether the opening sentence states exactly one percentage, and it is level."""
    opening = SENTENCE_END.split(transcript, maxsplit=1)[0]
    readings = PERCENTAGE.findall(opening)
    return len(readings) == 1 and readings[0].lower() in (str(level), LEVEL_WORDS[level])

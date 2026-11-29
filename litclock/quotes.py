"""Quote store and the daily rotation."""
import json
import random
import zlib

ONES = ["", "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven", "twelve",
        "thirteen", "fourteen", "fifteen", "sixteen", "seventeen", "eighteen", "nineteen"]
TENS = {20: "twenty", 30: "thirty", 40: "forty", 50: "fifty"}


def _number(n):
    if n < 20:
        return ONES[n]
    return TENS[n - n % 10] + ("-" + ONES[n % 10] if n % 10 else "")


def time_in_words(hour, minute):
    """'twenty-eight minutes past one', 'a quarter to six', 'midnight'..."""
    def name(h):
        return "midnight" if h % 24 == 0 else "noon" if h == 12 else ONES[h % 12 or 12]
    if minute == 0:
        n = name(hour)
        return n if n in ("midnight", "noon") else n + " o’clock"
    if minute == 15:
        return "a quarter past " + name(hour)
    if minute == 30:
        return "half past " + name(hour)
    if minute == 45:
        return "a quarter to " + name(hour + 1)
    if minute < 30:
        return f"{_number(minute)} minute{'s' if minute != 1 else ''} past {name(hour)}"
    left = 60 - minute
    return f"{_number(left)} minute{'s' if left != 1 else ''} to {name(hour + 1)}"


class QuoteStore:
    def __init__(self, path, family_friendly=True, borrow=True):
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        self.by_minute = {}
        for t, entries in raw.items():
            keep = [e for e in entries
                    if not (family_friendly and e.get("f") == "nsfw") and (borrow or not e.get("b"))]
            # Own quotes first, borrowed ones after, each group in a fixed shuffled order.
            rng = random.Random(zlib.crc32(t.encode()))
            own = [e for e in keep if not e.get("b")]
            lent = [e for e in keep if e.get("b")]
            rng.shuffle(own)
            rng.shuffle(lent)
            self.by_minute[t] = own + lent

    def count(self, hour, minute):
        return len(self.by_minute.get(f"{hour:02d}:{minute:02d}", []))

    def pick(self, when, skip=0):
        """The quote for this minute on this date. Each day steps to the next
        quote for that minute, so nothing repeats until all have been shown.
        `skip` moves along the same list, for "show me another one"."""
        t = f"{when.hour:02d}:{when.minute:02d}"
        entries = self.by_minute.get(t) or []
        if not entries:
            return plain_words(when)
        offset = zlib.crc32(("day" + t).encode())
        return entries[(when.date().toordinal() + offset + skip) % len(entries)]


def plain_words(when):
    """The time written out, for a minute with no quote."""
    words = time_in_words(when.hour, when.minute)
    return {"q": f"It is {words}.", "p": words, "t": "", "a": "no quote for this minute yet"}

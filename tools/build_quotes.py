#!/usr/bin/env python3
"""Build data/quotes.json for the clock.

Downloads seven community "literature clock" quote collections from GitHub,
merges them, removes duplicates, adds the extra files in data/, and reports
coverage. Run it again whenever you edit data/my_quotes.csv.

    python3 tools/build_quotes.py            # download (or use cache) and build
    python3 tools/build_quotes.py --offline  # only use files already in data/cache
"""
import argparse
import collections
import csv
import html
import json
import os
import re
import subprocess
import sys
import tempfile
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = os.path.join(ROOT, "data")
CACHE = os.path.join(DATA, "cache")

# name, raw file address, git repository (fallback), path inside the repository, layout
SOURCES = [
    ("johannesne", "https://raw.githubusercontent.com/JohsEnevoldsen/literature-clock/master/litclock_annotated.csv",
     "https://github.com/JohsEnevoldsen/literature-clock.git", "litclock_annotated.csv", "classic"),
    ("cdmoro", "https://raw.githubusercontent.com/cdmoro/literature-clock/main/quotes/quotes.en-GB.csv",
     "https://github.com/cdmoro/literature-clock.git", "quotes/quotes.en-GB.csv", "cdmoro"),
    ("elegantalchemist", "https://raw.githubusercontent.com/elegantalchemist/literaryclock/main/quote%20to%20image/litclock_annotated_br2.csv",
     "https://github.com/elegantalchemist/literaryclock.git", "quote to image/litclock_annotated_br2.csv", "classic"),
    ("kapoorankush", "https://raw.githubusercontent.com/kapoorankush/litclock/master/image-gen/litclock_annotated.csv",
     "https://github.com/kapoorankush/litclock.git", "image-gen/litclock_annotated.csv", "quoted"),
    ("srosebattles", "https://raw.githubusercontent.com/srosebattles/quoting_clock/master/src/components/Clock/litclock.csv",
     "https://github.com/srosebattles/quoting_clock.git", "src/components/Clock/litclock.csv", "classic"),
    ("colechang", "https://raw.githubusercontent.com/colechang/Literary-Clock/master/quotes.csv",
     "https://github.com/colechang/Literary-Clock.git", "quotes.csv", "classic"),
    ("captconrado", "https://raw.githubusercontent.com/CaptConrado/literaryclock/main/data/candidates.csv",
     "https://github.com/CaptConrado/literaryclock.git", "data/candidates.csv", "candidates"),
]
EXTRA_FILES = ["extras_public_domain.csv", "my_quotes.csv"]

AM_CUE = re.compile(r"\b(a\.?\s?m\.?|morning|breakfast|dawn|sunrise|forenoon|daybreak)\b", re.I)
PM_CUE = re.compile(r"\b(p\.?\s?m\.?|afternoon|evening|tonight|to-night|night|midnight|noon|midday|dinner|supper|"
                    r"dusk|sunset|lunch|luncheon|lunchtime|teatime)\b", re.I)


def fetch(name, url, repo, path):
    os.makedirs(CACHE, exist_ok=True)
    dest = os.path.join(CACHE, name + ".csv")
    try:
        with urllib.request.urlopen(url, timeout=60) as r:
            body = r.read()
        if len(body) < 10000:
            raise OSError("unexpectedly small file")
        open(dest, "wb").write(body)
        return dest
    except Exception as exc:
        print(f"  {name}: direct download failed ({exc}); trying git")
    try:
        with tempfile.TemporaryDirectory() as tmp:
            subprocess.run(["git", "clone", "--depth", "1", "-q", repo, tmp], check=True, timeout=600)
            body = open(os.path.join(tmp, path), "rb").read()
        open(dest, "wb").write(body)
        return dest
    except Exception as exc:
        print(f"  {name}: git download failed ({exc})")
    return dest if os.path.exists(dest) else None


def tidy(text):
    text = re.sub(r"<br\s*/?>", " ", text, flags=re.I)
    text = re.sub(r"<[^>]+>", "", text)
    text = html.unescape(text).replace("\u00a0", " ")
    return re.sub(r"\s+", " ", text).strip()


def key(quote):
    return re.sub(r"[^a-z0-9]+", "", quote.lower())[:80]


def read_rows(path, layout):
    rows = []
    with open(path, encoding="utf-8", errors="replace", newline="") as f:
        if layout == "quoted":          # pipe-separated with CSV-style "quoted" fields
            lines = csv.reader(f, delimiter="|", quotechar='"')
        else:
            lines = (line.rstrip("\r\n").split("|") for line in f)
        for n, p in enumerate(lines):
            if layout == "cdmoro":
                if n == 0 or len(p) < 7:
                    continue
                t, phrase, quote, title, author = p[0], p[2], p[3], p[4], p[5]
                flag = "sfw" if p[6].strip().lower() == "true" else "nsfw"
            elif layout == "candidates":   # machine-mined; keep only confident, well-scored rows
                if n == 0 or len(p) < 8 or p[5] == "guess":
                    continue
                try:
                    if float(p[6]) < 4:
                        continue
                except ValueError:
                    continue
                t, phrase, quote, title, author = p[:5]
                author = re.sub(r"^graf ", "", author)
                flag = "unknown"
            else:
                if len(p) < 5 or not re.match(r"^\d\d:\d\d$", p[0]):
                    continue
                t, phrase, quote, title, author = p[:5]
                flag = (p[5].strip().lower() if len(p) > 5 else "unknown") or "unknown"
                flag = {"nswf": "nsfw", "yes": "nsfw", "no": "sfw"}.get(flag, flag)
                if flag not in ("sfw", "nsfw"):
                    flag = "unknown"
            quote, phrase, title, author = tidy(quote), tidy(phrase), tidy(title), tidy(author)
            if "\ufffd" in quote or not quote or not re.match(r"^([01]\d|2[0-3]):[0-5]\d$", t):
                continue
            if len(quote) > 700 or phrase.lower() not in quote.lower():
                continue
            rows.append({"time": t, "phrase": phrase, "quote": quote, "title": title, "author": author, "flag": flag})
    return rows


def hour_ambiguous(entry):
    """True when nothing in the quote says morning or evening, so it reads
    correctly twelve hours away as well."""
    if re.search(r"\b(1[3-9]|2[0-3]|0\d)[:.h]\d\d\b", entry["phrase"]):
        return False
    return not AM_CUE.search(entry["quote"]) and not PM_CUE.search(entry["quote"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--offline", action="store_true", help="do not download; use data/cache")
    ap.add_argument("--min-own", type=int, default=3,
                    help="borrow from the same time twelve hours away when a minute has fewer quotes than this")
    args = ap.parse_args()

    merged, seen, flags = collections.defaultdict(list), {}, {}
    used_sources = 0
    for name, url, repo, path, layout in SOURCES:
        dest = os.path.join(CACHE, name + ".csv")
        if not args.offline:
            dest = fetch(name, url, repo, path)
        if not dest or not os.path.exists(dest):
            print(f"  {name}: not available, skipped")
            continue
        used_sources += 1
        rows, new = read_rows(dest, layout), 0
        for r in rows:
            k = (r["time"], key(r["quote"]))
            if k in seen:
                if r["flag"] == "nsfw":
                    seen[k]["flag"] = "nsfw"
                elif r["flag"] == "sfw" and seen[k]["flag"] == "unknown":
                    seen[k]["flag"] = "sfw"
                continue
            seen[k] = r
            r["src"] = name
            merged[r["time"]].append(r)
            new += 1
        print(f"  {name}: {len(rows)} quotes, {new} new")
    if not used_sources:
        sys.exit("No quote collection could be downloaded. Check the internet connection and run again.")

    for fname in EXTRA_FILES:
        path = os.path.join(DATA, fname)
        if not os.path.exists(path):
            continue
        rows, new = read_rows(path, "classic"), 0
        for r in rows:
            k = (r["time"], key(r["quote"]))
            if k in seen:
                if fname == "my_quotes.csv":      # your own file decides whether a quote is shown
                    seen[k]["flag"] = r["flag"]
                continue
            if r["phrase"].lower() not in r["quote"].lower():
                print(f"  {fname}: time phrase '{r['phrase']}' is not in its quote ({r['time']}); it will not be bold")
            seen[k] = r
            r["src"] = fname
            merged[r["time"]].append(r)
            new += 1
        print(f"  {fname}: {len(rows)} quotes, {new} new")

    # data/flag_overrides.csv lets you un-hide (or hide) a quote: time|title|sfw or nsfw
    opath = os.path.join(DATA, "flag_overrides.csv")
    if os.path.exists(opath):
        applied = 0
        with open(opath, encoding="utf-8") as f:
            for line in f:
                p = [x.strip() for x in line.rstrip("\r\n").split("|")]
                if len(p) < 3 or not re.match(r"^\d\d:\d\d$", p[0]) or p[2] not in ("sfw", "nsfw"):
                    continue
                for e in merged[p[0]]:
                    if e["title"].lower().startswith(p[1].lower()):
                        e["flag"] = p[2]
                        applied += 1
        print(f"  flag_overrides.csv: {applied} quotes re-flagged")

    minutes = [f"{h:02d}:{m:02d}" for h in range(24) for m in range(60)]
    out, borrowed_total = {}, 0
    for t in minutes:
        own = [dict(e) for e in merged[t]]
        entries = [{"q": e["quote"], "p": e["phrase"], "t": e["title"], "a": e["author"], "f": e["flag"]} for e in own]
        safe_own = sum(1 for e in own if e["flag"] != "nsfw")
        if safe_own < args.min_own:
            h, m = int(t[:2]), t[3:]
            twin = f"{(h + 12) % 24:02d}:{m}"
            have = {key(e["quote"]) for e in own}
            for e in merged[twin]:
                if hour_ambiguous(e) and key(e["quote"]) not in have:
                    entries.append({"q": e["quote"], "p": e["phrase"], "t": e["title"], "a": e["author"],
                                    "f": e["flag"], "b": 1})
                    borrowed_total += 1
        out[t] = entries

    # write beside it and swap, so a power cut never leaves half a file
    target = os.path.join(DATA, "quotes.json")
    with open(target + ".tmp", "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, separators=(",", ":"))
        f.flush()
        os.fsync(f.fileno())
    os.replace(target + ".tmp", target)

    def tally(safe_only):
        c = collections.Counter()
        for t in minutes:
            n = sum(1 for e in out[t] if not (safe_only and e["f"] == "nsfw"))
            c[min(n, 5)] += 1
        return c
    total = sum(len(v) for v in merged.values())
    print(f"\n{total} quotes for {sum(1 for t in minutes if merged[t])} of 1440 minutes "
          f"(plus {borrowed_total} borrowed from twelve hours away)")
    for label, safe in (("all quotes", False), ("family-friendly only", True)):
        c = tally(safe)
        print(f"  {label}: " + ", ".join(f"{c[n]} minutes with {n}{'+' if n == 5 else ''}" for n in range(6)))
    empty = [t for t in minutes if not [e for e in out[t] if e["f"] != "nsfw"]]
    if empty:
        print("  minutes with nothing to show (the clock falls back to plain words): " + " ".join(empty))
    print("Wrote data/quotes.json")


if __name__ == "__main__":
    main()

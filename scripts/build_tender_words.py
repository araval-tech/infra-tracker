#!/usr/bin/env python3
"""Rebuild src/infra_tracker/tender_words.txt: the ordinary English words of the readable-title check
(tender_titles.py, docs/architecture.md "Readable tender titles").

A word is listed when it is a lower-case entry of the system English dictionary (/usr/share/dict, dev time only) and
it is used in a stored tender title or in a stored readable title (tender_title_rewrites.en). Words that are also
Indian names or places (Ram, Khan, Erode, Bass ...) are left out (DENY): a listed word is not protected as a name.

    python3 scripts/build_tender_words.py data/tracker.db > src/infra_tracker/tender_words.txt   (then review the diff)
"""
import re
import sqlite3
import sys

DENY = set("""
ram rama raj raja rani shah khan sahib guru swami mahatma sheikh karma samba agar bassi bani din bah auras kale erode
cola bolero sari pant bush bass peer crass gird ware ah col rev pt ms gr rs ex re rehi reis john jay ken mike lama
yogi imam sham gad nag mama dad lad lads monk lord hero lion swan moon star gem rose maharaja sultan diamond baby sat
mas mes tor kc mu ma mo pa ho la ha ann bill jack jam jig ding mutt sulk lump muck pun prow seer sera doth ale ass gm
nawab begum pandit sadhu sant tilak lotus tiger ganges
""".split())


def main(db: str) -> None:
    words = set()
    for f in ("/usr/share/dict/american-english", "/usr/share/dict/british-english"):
        try:
            for w in open(f, encoding="utf-8", errors="ignore"):
                w = w.strip()
                if w and w[0].islower() and w.isalpha() and w.isascii():
                    words.add(w)
        except OSError:
            pass
    if not words:
        sys.exit("no system dictionary (/usr/share/dict/american-english)")
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    texts = [r[0] or "" for r in con.execute("select title from tenders")]
    try:
        texts += [r[0] or "" for r in con.execute("select en from tender_title_rewrites")]
    except sqlite3.OperationalError:
        pass
    used = {w.lower() for t in texts for w in re.findall(r"[A-Za-z]+", t)}
    keep = sorted(w for w in used if w in words and w not in DENY and len(w) >= 2)
    print("# English dictionary words that tender titles (official or readable) use as ordinary words, lower case.")
    print("# Made by scripts/build_tender_words.py; reviewed by hand (docs/architecture.md \"Readable tender titles\").")
    print("\n".join(keep))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "data/tracker.db")

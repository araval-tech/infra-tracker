#!/usr/bin/env python3
"""Rebuild src/infra_tracker/name_words.txt: ordinary English words of project, line and corridor names that the
tender-title word lists (tender_words.txt, tender_title_words.py) do not hold, for the check of the names' translations
(name_i18n.py, docs/i18n/data.md).

A word is listed when it is a lower-case entry of the system English dictionary (/usr/share/dict, dev time only), at
least four letters long, and used in a name of the export (projects.min.json, rail/, metro/, corridors, sh/, cr/).
Words that are also Indian names or places are left out (DENY): a listed word is not protected as a name, so the
translation may write it in the language's words.

    python3 scripts/build_name_words.py app/public/data > src/infra_tracker/name_words.txt   (then review the diff)
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from infra_tracker.tender_titles import _common_latin  # noqa: E402

FILES = ("projects.min.json", "rail/projects.min.json", "metro/lines.min.json", "corridors.min.json",
         "sh/projects.min.json", "cr/projects.min.json", "sx/projects.min.json")
DENY = set("""
ram rama raj raja rani shah khan sahib guru swami mahatma sheikh karma samba agar bassi bani auras kale erode cola
bolero sari pant bush bass peer crass gird ware john jack moon star rose lotus tiger ganges sultan diamond maharaja
nawab begum pandit sadhu sant tilak hero lion swan sangam ghat mandi bazar bazaar pali sona rupa kali durga devi
shiva krishna indra surya chandra ganga yamuna narmada kaveri cauvery godavari teesta tapi sabarmati mahanadi
brahmaputra kosi gomti betwa chambal sindh indus ravi beas sutlej jhelum chenab sarayu ghaghara gandak hooghly
atlas bile bulb canning dawn dharma dive divine dose dosed drops esplanade lava mail mania manor princess sang silk
sinner taro tiro
""".split())


def main(out: str) -> None:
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
    used = set()
    for rel in FILES:
        p = Path(out) / rel
        if not p.exists():
            continue
        for r in json.loads(p.read_text(encoding="utf-8")).get("rows", []):
            for k in ("name", "corridor_name"):
                if isinstance(r.get(k), str):
                    used |= {w.lower() for w in re.findall(r"[A-Za-z]+", r[k])}
    keep = sorted(w for w in used if w in words and w not in DENY and len(w) >= 4 and not _common_latin(w))
    print("# Ordinary English words of project / line / corridor names beyond the tender-title lists, lower case.")
    print("# Made by scripts/build_name_words.py; reviewed by hand (docs/i18n/data.md).")
    print("\n".join(keep))


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "app/public/data")

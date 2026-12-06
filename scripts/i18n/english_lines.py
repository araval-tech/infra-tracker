#!/usr/bin/env python3
"""Count the lines of a translated page that still read in English (data contract 2.36 proof, docs/i18n/data.md).

A line is a visible text node of the page's body (scripts, styles, <noscript> and <template> left out). It reads in
English when it has a Latin word of three letters or more that is not all capitals (codes such as NH, EPC, ROB and
NH 24 are not English text) and no letter of the page's own script. Lines inside an element marked lang="en" are the
official English names the translated pages keep on purpose; they are counted apart ("official").

    python3 scripts/i18n/english_lines.py PAGE.html [--lang hi] [--list]
"""
import argparse
import html.parser
import re
import sys

SCRIPT = {"hi": (0x0900, 0x097F), "mr": (0x0900, 0x097F), "bn": (0x0980, 0x09FF), "gu": (0x0A80, 0x0AFF),
          "ta": (0x0B80, 0x0BFF), "te": (0x0C00, 0x0C7F)}
SKIP = {"script", "style", "noscript", "template", "svg", "title", "head"}
VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "track", "wbr"}


class P(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack = []  # (tag, lang_en, skip)
        self.lines = []  # (text, official)

    def handle_starttag(self, tag, attrs):
        if tag in VOID:
            return
        a = dict(attrs)
        parent_en = self.stack[-1][1] if self.stack else False
        parent_skip = self.stack[-1][2] if self.stack else False
        lang = a.get("lang")
        en = (lang or "").lower().startswith("en") if lang is not None else parent_en
        if tag == "html":
            en = False
        # (a hidden <div> is not skipped: streamed pages hold their whole body in one until a script shows it)
        self.stack.append((tag, en, parent_skip or tag in SKIP))

    def handle_endtag(self, tag):
        if tag in VOID:
            return
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                return

    def handle_data(self, data):
        if self.stack and self.stack[-1][2]:
            return
        t = re.sub(r"\s+", " ", data).strip()
        if t and re.search(r"\w", t):
            self.lines.append((t, bool(self.stack and self.stack[-1][1])))


def english(line: str, lang: str) -> bool:
    a, b = SCRIPT[lang]
    if any(a <= ord(c) <= b for c in line):
        return False
    return any(not w.isupper() for w in re.findall(r"[A-Za-z]{3,}", line))


def measure(path: str, lang: str) -> dict:
    p = P()
    s = open(path, encoding="utf-8").read()
    m = re.search(r"<body[^>]*>(.*)</body>", s, re.S)
    p.feed(m.group(1) if m else s)
    total = len(p.lines)
    off = [t for t, o in p.lines if o]
    eng = [t for t, o in p.lines if not o and english(t, lang)]
    return {"lines": total, "english_only": len(eng), "official_english": len(off), "english": eng, "official": off}


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("page")
    ap.add_argument("--lang", default="hi")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()
    r = measure(a.page, a.lang)
    print(f"{a.page}: {r['lines']} lines, {r['english_only']} English-only, {r['official_english']} official English names")
    if a.list:
        for x in r["english"]:
            print("  ", x[:160])

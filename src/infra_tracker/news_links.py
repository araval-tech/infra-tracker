"""Links inside a news article to our own pages (owner, 10-Dec-2026: "add links when we are using bidder's name, for
better interconnectivity"; "packages can link back to the packages page").

`find` reads an article in reading order (`reading_order`: the lede, the key facts' values, then each section's
paragraphs, bullets and table cells) and returns, once per page, the first mention of:

  builder   a firm with a public builder page (builders/index.json; a firm the builders rules hold back, e.g. one
            named after a person, has no page and is never linked): its name, the name without "Ltd" / "Limited",
            or a spelling the builders export lists (also_written), case-sensitive, as a whole word; never an
            agency's short name ("MSRDC"), and a word of 3 letters or fewer only as a listed spelling ("PNC")
  package   "Package VIII" / "Package 8" / "Pkg IIA" when one of the story's corridors has exactly one package of that
            number with a page; the story's own package, line or stretch by its two ends ("Haridwar–Nagina")
  corridor  one of the story's corridors by its name or an alias ("Vadodara–Mumbai Expressway")

as [{text, href, kind, name}], `text` exactly as the article prints it. The site (app/src/lib/news-links.ts) and the
owner's review page (`segments`) link the first occurrence of each `text` in the same reading order, once.
"""
from __future__ import annotations

import re
from pathlib import Path

DASHES = "–—-"
_DASH = r"\s*[–—-]\s*"
_LEFT = r"(?<![\w&])"
_RIGHT = r"(?!\w)"
_PKG = re.compile(_LEFT + r"(?:[Pp]ackage|PACKAGE|Pkg\.?)\s*(?:[Nn]o\.?\s*)?[-–]?\s*(?P<tok>[IVXL]+[A-Z]?|\d+[A-Z]?)" + _RIGHT)
_ROMAN = {"I": 1, "V": 5, "X": 10, "L": 50}


def reading_order(article: dict) -> list[str]:
    """The texts that may carry a link, in the order a reader meets them (headline, dek and notes carry none)."""
    out = [str(article.get("lede") or "")]
    out += [str(k.get("value") or "") for k in article.get("key_facts") or []]
    for s in article.get("sections") or []:
        out += [str(p) for p in s.get("paragraphs") or []]
        out += [str(b) for b in s.get("bullets") or []]
        for r in (s.get("table") or {}).get("rows") or []:
            out += [str(c) for c in r]
    return out


def _roman(t: str) -> int | None:
    if not t or any(c not in _ROMAN for c in t):
        return None
    n = 0
    for i, c in enumerate(t):
        v = _ROMAN[c]
        n += -v if i + 1 < len(t) and _ROMAN[t[i + 1]] > v else v
    return n


def package_key(tok: str) -> str:
    """'VIII', '8' -> '8'; 'IIA', '2A' -> '2A' (a package number however it is written)."""
    t = tok.strip().upper()
    m = re.fullmatch(r"([IVXL]+|\d+)([A-Z]?)", t)
    if not m:
        return t
    num = str(int(m.group(1))) if m.group(1).isdigit() else str(_roman(m.group(1)) or m.group(1))
    return num + m.group(2)


def _loose(name: str) -> str:
    """A name as a pattern that takes any dash and spacing around it ("Vadodara–Mumbai" = "Vadodara - Mumbai")."""
    parts = re.split(r"\s*[–—-]\s*", name.strip())
    return _DASH.join(r"\s+".join(re.escape(w) for w in p.split()) for p in parts)


def _ends(name: str) -> tuple[str, str] | None:
    """The two ends a stretch is named by: '4L of Haridwar – Nagina section' -> ('Haridwar', 'Nagina');
    'Ahmedabad Metro Phase 3: Thaltej Gam – Godhavi' -> ('Thaltej Gam', 'Godhavi'). Capitalised words only."""
    n = name.split(":", 1)[-1].split("·", 1)[-1]
    n = re.sub(r"\([^)]*\)|\[[^\]]*\]", " ", n)
    m = re.search(r"\s*[–—]\s*|\s+-\s+|(?<=[a-z])-(?=[A-Z])", n)
    if not m:
        return None
    left, right = n[: m.start()].split(), n[m.end():].split()
    a: list[str] = []
    for w in reversed(left):
        if not w[:1].isupper():
            break
        a.insert(0, w)
    b: list[str] = []
    for w in right:
        if not w[:1].isupper() or re.fullmatch(r"(?i)section|stretch|road|package|pkg", w):
            break
        b.append(w)
    a = [w for w in a if not re.fullmatch(r"(?i)start|end|of", w)]
    if not a or not b or a == b or re.search(r"[–—-]", " ".join(b)):
        return None
    return " ".join(a), " ".join(b)


Target = tuple[re.Pattern, str, str, str, str]  # (pattern, key, href, kind, name)


def _targets(root: Path | None, story: dict, files=None) -> tuple[list[Target], dict[str, tuple[str, str, str]]]:
    """The patterns this story's article may link by, and its packages by number: {key: (project id, href, name)}."""
    from .builders_export import strip_legal

    def get(rel: str):
        if files is not None:
            return files.get(rel)
        if root is not None and (Path(root) / rel).is_file():
            import json
            try:
                return json.loads((Path(root) / rel).read_text(encoding="utf-8"))
            except ValueError:
                return None
        return None

    def has_page(pid: str) -> bool:
        return get(f"projects/{pid}.json") is not None

    out: list[Target] = []
    # builders: one alternation, each spelling to one firm (a spelling two firms share links neither)
    owner: dict[str, str | None] = {}
    names: dict[str, str] = {}
    # an agency's short name is never a builder's link ("MSRDC" is the agency; the firm "MSRDC Ltd" links by its name)
    agencies = {str(a.get("label") or "") for a in (get("agencies/index.json") or {}).get("rows") or []}
    for r in (get("builders/index.json") or {}).get("rows") or []:
        slug, name = r.get("slug"), r.get("name")
        if not slug or not name:
            continue
        names[slug] = name
        bare = re.sub(r"\s+", " ", re.sub(r"(?i)(?<![a-z])(?:pvt|private|ltd|limited|llp)(?![a-z])\.?", " ", name)).strip(" ,.")
        for v in {name, bare, strip_legal(name), *(r.get("also_written") or [])}:
            v = re.sub(r"\s+", " ", str(v)).strip()
            if len(v) < 3 or v in agencies:
                continue
            if " " not in v and len(v) <= 3 and v not in (r.get("also_written") or []):
                continue  # "SMS", "NCC" cut from "SMS Limited", "NCC Ltd": a short word links only as a listed spelling
            owner[v] = slug if owner.get(v, slug) == slug else None
    for v, slug in sorted(owner.items(), key=lambda kv: -len(kv[0])):
        if slug:
            out.append((re.compile(_LEFT + _loose(v) + _RIGHT), f"builder:{slug}", f"/builder/{slug}/", "builder",
                        names[slug]))
    # packages by number, from the story's corridors (and its own package's label)
    by_no: dict[str, set[str]] = {}
    label: dict[str, str] = {}
    for p in story.get("projects") or []:
        if p.get("kind") != "corridor":
            continue
        card = get(f"projects/{p['id']}.json") or {}
        for k in card.get("packages") or []:
            m = _PKG.search(str(k.get("package_label") or "")) or _PKG.search(str(k.get("name") or ""))
            key = package_key(m.group("tok")) if m else (str(k["package_no"]) if k.get("package_no") else None)
            if key and k.get("id"):
                by_no.setdefault(key, set()).add(k["id"])
                label[k["id"]] = str(k.get("name") or k["id"])
        for v in {card.get("name") or p.get("name"), *(card.get("aliases") or [])}:
            if v and len(str(v)) >= 6 and p.get("href"):
                out.append((re.compile(_LEFT + _loose(str(v)) + _RIGHT), f"corridor:{p['id']}", p["href"], "corridor",
                            str(card.get("name") or p.get("name"))))
    for p in story.get("projects") or []:
        if p.get("kind") == "corridor" or not p.get("href"):
            continue
        m = _PKG.search(str(p.get("name") or "").split("·", 1)[-1])
        if m:
            by_no.setdefault(package_key(m.group("tok")), set()).add(p["id"])
            label[p["id"]] = str(p.get("name") or p["id"])
        elif ends := _ends(str(p.get("name") or "")):
            pat = _LEFT + _loose(ends[0]) + _DASH + _loose(ends[1]) + _RIGHT
            out.append((re.compile(pat), f"project:{p['id']}", p["href"], "package" if p["kind"] == "highway" else
                        p["kind"], str(p.get("name"))))
    own = {p["id"]: p.get("href") for p in story.get("projects") or [] if p.get("href")}
    pkgs: dict[str, tuple[str, str, str]] = {}
    for key, ids in by_no.items():
        if len(ids) == 1:  # two packages numbered alike (two phases of one corridor): neither is linked by number
            pid = next(iter(ids))
            href = own.get(pid) or (f"/p/{pid}/" if has_page(pid) else None)
            if href:
                pkgs[key] = (pid, href, label[pid])
    return out, pkgs


def find(story: dict, article: dict, *, root: Path | None = None, files=None) -> list[dict]:
    """[{text, href, kind, name}] for this article: the first mention of each page, in reading order."""
    targets, pkgs = _targets(root, story, files)
    links: list[dict] = []
    done: set[str] = set()
    for text in reading_order(article):
        hits = []
        for pat, key, href, kind, name in targets:
            hits += [(m.start(), m.end(), key, href, kind, name) for m in pat.finditer(text)]
        if pkgs:
            for m in _PKG.finditer(text):
                if (k := package_key(m.group("tok"))) in pkgs:
                    pid, href, name = pkgs[k]
                    hits.append((m.start(), m.end(), f"project:{pid}", href, "package", name))
        hits.sort(key=lambda h: (h[0], -(h[1] - h[0])))
        end = -1
        for s, e, key, href, kind, name in hits:
            if s < end:
                continue
            end = e
            if key in done:
                continue
            done.add(key)
            links.append({"text": text[s:e], "href": href, "kind": kind, "name": name})
    return _first_wins(article, links)


def _first_wins(article: dict, links: list[dict]) -> list[dict]:
    """Keep a link only if `segments` puts it where `find` found it (two links printed the same way, or a text that
    first shows up inside another link, would otherwise point the reader at the wrong page): rendered once, in order."""
    once: list[dict] = []
    for ln in links:
        if ln["text"] not in {x["text"] for x in once}:
            once.append(ln)
    seen: set[str] = set()
    shown: set[tuple[str, str]] = set()
    for text in reading_order(article):
        shown |= {(p, h) for p, h in segments(text, once, seen) if h}
    return [ln for ln in once if (ln["text"], ln["href"]) in shown]


def segments(text: str, links: list[dict], seen: set[str]) -> list[tuple[str, str | None]]:
    """[(piece, href or None)] of one text: the first occurrence of each link's `text` not yet linked (`seen` carries
    the linked texts across the article), as a whole word. app/src/lib/news-links.ts does the same for the site."""
    out: list[tuple[str, str | None]] = []
    rest = text
    while rest:
        best = None
        for ln in links:
            if ln["text"] in seen:
                continue
            m = re.search(_LEFT + re.escape(ln["text"]) + _RIGHT, rest)
            if m and (best is None or m.start() < best[0] or (m.start() == best[0] and len(ln["text"]) > len(best[1]["text"]))):
                best = (m.start(), ln)
        if best is None:
            out.append((rest, None))
            break
        i, ln = best
        if i:
            out.append((rest[:i], None))
        out.append((ln["text"], ln["href"]))
        seen.add(ln["text"])
        rest = rest[i + len(ln["text"]):]
    return [(p, h) for p, h in out if p]

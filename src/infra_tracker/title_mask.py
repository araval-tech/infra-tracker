"""Private people named in a tender title: the name is withheld, the rest of the title stays.

Small local works are located by whose house, shop or field they pass ("CC road from the house of Shri X to the
house of Y", "X ke ghar se Y ke khet tak", "near X's shop"). The project publishes no names of individuals, so the
name is replaced by `names.MARKER` ("[name withheld]") in every title we store for display, publish or index; the
portal link still leads to the original notice. Rules only, and deliberately narrow:

  possession, English   house / residence / home / shop / field / land / plot / farm / tubewell / kothi / h/o / r/o
                        "of" + a name ("house of Man Singh Fauji to ..."): the name is masked up to the next
                        connecting word, number or punctuation mark
  possession, Hindi     a name + "ke / ki" + ghar / makan / khet / dukan / bag / kothi / plot / darwaje / nalkoop ...
                        ("Rakesh Singh ke ghar tak"): the words before "ke", back to the previous connecting word
  possessive            "near Ramesh Kumar's house / shop / field"
  honorific + name      Shri / Sri / Sh. / Smt. / Mr. / Mrs. / Late + a name, anywhere, UNLESS it reads as a place,
                        road, scheme, institution, deity or office holder: a place word in or right after the name
                        (Marg, Chowk, Nagar, Setu, College, Hospital, Mandir, Stadium, Yojana ...), a deity or saint
                        (Shri Ram, Sri Guru ...), a known public figure, or MLA / MP / Minister beside it

Never masked: a role without a name ("pradhan ke ghar", "house of the Sarpanch"), institutions ("land of Forest
Department", "field of Government School"), "guest house of ...", and public figures used as names of places, roads,
schemes or institutions (Sardar Patel Ring Road, Dr. Ambedkar Chowk, Rajiv Gandhi ..., Atal Setu): those carry no
possession phrase and "Dr." / "Sardar" are not honorifics here.

Known misses (kept narrow on purpose): a bare "X house" with no "of" / "'s" / honorific, a second name after "to"
("house of A to B"), and "A ke B ke ghar" (only B is masked).
"""
from __future__ import annotations

import re

from .names import MARKER

_TOKEN = re.compile(r"[A-Za-z][A-Za-z.']*|\d+|[^\sA-Za-z\d]")

# words that end a name (connectors, Hindi postpositions, road / place / work words)
_STOP = frozenset("""
to upto up till until via in at near and or towards toward under on for with by through from then also side
including incl inc of the a an this that which is are was
se tak me men mein main mai mei par pe pr hote hote hue huye hui huai hokar hoker hota hoti aur evam evm v va wa tatha
ki ke ka ko kee kay kr tk taraf or aage age piche peeche samne saamne pas paas bagal nikat sameep hetu wale wali wala
road rd marg sadak sarak rasta raste gali galli lane street path nala nali nallah drain nahar canal pulia puliya
bridge pul mandir temple masjid mosque school vidyalaya vidyalay college chauraha chowk chauk tiraha basti tola tol
purwa purva gram gaon gaun village vill ward no nagar colony mohalla mohallah muhalla panchayat block tehsil teh
distt district dist left right link pitch pwd pmgsy cc rcc pcc interlocking kharanja khadanja nirman karya work
sampark construction repair repairing wall bund culvert km chainage rd phase sector lot part house ghar makan
khet shop dukan residence field land plot farm transformer tubewell handpump hand pump tank talab pokhar pond chak
both each all various different other others new old existing main tri junction mor mod more turn point crossing
section division subdivision circle zone behind opposite opp during
""".split())

# a person described by office, not by name: never masked on its own, and cut from the front of a masked name
_ROLE = frozenset("""
pradhan sarpanch mukhiya mukhia tahsildar tehsildar lekhpal patwari numberdar lambardar nambardar chairman
councillor councilor parshad parshid sabhasad member mla mp minister mantri vidhayak sansad sdm dm bdo collector
commissioner president secretary adhyaksh adhyaksha pramukh upsarpanch up subedar subadar hawaldar havildar
purv bhutpurv ex former retired retd rtd master masterji teacher doctor vaid pujari pandit maulvi imam mahant
thekedar contractor dealer kotedar kotdar owner landlord zamindar jamindar kisan farmer
""".split())

# a group, an institution or a thing after "house of / land of": not a person
_NOT_PERSON = frozenset("""
school college vidyalaya vidyalay mandir temple masjid mosque church gurudwara gurdwara panchayat samiti society
department deptt dept office bank company ltd limited hospital trust board corporation nigam forest govt government
police thana station railway railways pwd nhai university sangh club committee bhawan bhavan kendra centre center
anganwadi community people villagers farmers public private sc st obc beneficiaries owners residents families
tribe tribes caste castes muslims hindus mahadalit dalit dalits harijan harijans adivasi island colony basti
mohalla tola village gram nagar ward sabha mandal parishad palika nigam authority mission scheme yojana
god lord representatives parliament commons assembly worship prayer
""".split())

# a place, road, scheme or institution word in or right after an honorific's name: it is a named place, not a person
_PLACE = frozenset("""
marg road rd path chowk chauk chauraha circle square junction nagar puram pur vihar enclave colony ward mohalla
setu bridge pul flyover expressway highway corridor ring bypass tunnel college school vidyalaya vidyalay mahavidyalaya
university institute academy hospital chikitsalaya medical stadium park udyan garden bagh temple mandir math dham
ashram ashrama peeth trust sansthan samiti society foundation memorial smarak smriti statue murti moorti pratima
dwar gate bhawan bhavan hall auditorium library museum station terminal airport port market mandi bazar bazaar
yojana yojna scheme mission abhiyan award puraskar jayanti mela fair mahotsav utsav ghat hostel kund sarovar lake dam barrage canal nahar
gaushala goshala gurudwara church dargah mazar akhara sabha sangh club complex tower plaza mall mills mill
sugar industries ltd limited pvt company corporation enterprises constructions sons bros traders
""".split())

# deities, saints and epithets after Shri / Sri / Shree: a temple or a road, not a private person
_DEITY = frozenset("""
ram rama krishna krishan hanuman ganesh ganesha ganpati shiv shiva shankar mahadev durga kali lakshmi laxmi
saraswati vishnu narayan jagannath balaji venkateswara venkateshwara tirupati ayyappa murugan sai guru sant baba
mata maa devi dev devta bhagwan prabhu swami maharaj maharishi mahavir mahaveer buddha badrinath kedarnath
kashi vishwanath jagannatha mahaprabhu somnath dwarkadhish nath shyam radha sita amarnath vaishno hari har govind gobind nanak
bajrang bajrangbali ravidas raidas valmiki balmiki kabir chaitanya ramanuj ramanujacharya shankaracharya vivekananda aurobindo
gurudwara harmandir anandpur hemkunt hazur darbar akal takht
""".split())

# public figures: with or without a place word after them, an honorific + one of these is left alone
_PUBLIC = re.compile(
    r"(?:narendra\s+modi|atal\s+bihari|vajpayee|rajiv\s+gandhi|indira\s+gandhi|mahatma\s+gandhi|sardar\s+patel|"
    r"vallabh\s?bhai|ambedkar|lal\s+bahadur|shastri\s+ji|jawahar\s?lal|nehru|abdul\s+kalam|shivaji|maharana\s+pratap|"
    r"deen\s?dayal|shyama\s+prasad|subhas[h]?\s+chandra|bhagat\s+singh|birsa\s+munda|jyotiba|savitribai|kanshi\s?ram|"
    r"ram\s+manohar\s+lohia|jai\s?prakash\s+narayan|karpoori|charan\s+singh|devi\s+lal|biju\s+patnaik|"
    r"rajendra\s+prasad|radhakrishnan|tagore|vivekanand|chhatrapati|rani\s+laxmi|ahilyabai|kamaraj|annadurai|"
    r"karunanidhi|jayalalith|m\.?\s?g\.?\s?r|n\.?\s?t\.?\s?r|y\.?\s?s\.?\s?r|bal\s+thackeray|yogi\s+adityanath|"
    r"droupadi\s+murmu|amit\s+shah|nitin\s+gadkari)", re.I)
_OFFICE = re.compile(r"(?i)\b(?:mla|mlc|mp|m\.l\.a|m\.p|minister|mantri|vidhayak|sansad|hon'?\s?ble|honourable|"
                     r"mananiya|chief\s+minister|governor|rajyapal|speaker|chairman|adhyaksh|mplads?|mlalad|"
                     r"member\s+(?:of\s+)?par\w*ment|rajya\s+sabha|lok\s+sabha|vidhan\s+sabha)\b")

# "SH." is a sub-head in hill-state titles and "mr" a metalled road: those two only in their usual spelling
_HON = (r"(?:(?i:shri|shree|sri|sree|smt\.?|shrimati|srimati|shreemati|late|swargiya)|Sh\.|Mrs?\.?|MRS?\.|Sv\.|Sva\.)")
_HON_TOKEN = frozenset("shri shree sri sree sh sh. smt smt. shrimati srimati shreemati mr mr. mrs mrs. ms. late lt. "
                       "sv. swargiya sva. dr dr. thakur pt pt. pandit mohd mohd. md md. mohammad mohammed kumari km. "
                       "er er. adv adv. haji hazi master ji jee sahab saheb".split())
_SOFT_HON = frozenset("shri shree sri sree".split())  # Shri Ram Mandir: the deity guard applies only to these

_POSS_NOUN = (r"houses?|homes?|residences?|resi|shops?|fields?|land|plots?|farm|farm\s?house|tube\s?well|bore\s?well|"
              r"kothi|bungalow|dera|khet|makan|makaan|ghar|orchard|flour\s+mill|atta\s+chakki")
# "house of X" (never "guest house of ...")
_OF = re.compile(rf"(?i)(?<![A-Za-z])(?:(?:{_POSS_NOUN})\s+(?:of|off)|h\s?/\s?o)(?![A-Za-z])\s*(?:the\s+)?")
_OF_GUARD = re.compile(r"(?i)(?:guest|rest|power|pump|ware|store|circuit|club|court|light|customs?|dak|inspection|"
                       r"staff|toll|green|boat|slaughter|meter|switch|control|generator|engine|play|sports|cricket|"
                       r"paddy|football|helipad|parade|oil|gas|coal|air|nursing|shelter|officers?|old\s+age|children|"
                       r"funeral|transit|quarantine|remand|observation|night)\s*$")
_HI_NOUN = (r"ghar|ghr|makan|makaan|khet|dukan|dukaan|bag|bagh|bagiya|bageecha|bagicha|kothi|plot|darwaje|darwaza|"
            r"darvaje|nalkoop|nalkup|tubewell|tubel|awas|aawas|niwas|nivas|house|shop|chakki|kuan|kua|kuaan|"
            r"boring|ahata|hata|bada|baithak|khalihan|jameen|zameen|jamin|tal|bore|field|trolley|chabutra|sahan")
_KE = re.compile(rf"(?i)(?<![A-Za-z])(?:ke|ki|kee|kay|k|ka)\s+(?:{_HI_NOUN})(?![A-Za-z])")
_POSS = re.compile(rf"(?i)['’]\s?s\s+(?:{_POSS_NOUN})(?![A-Za-z])")
_HON_RE = re.compile(rf"(?<![A-Za-z])(?:{_HON})(?![A-Za-z])\s*")
_HON_BEFORE = re.compile(r"(?i)(?:\bpm|school|college|vidyalaya|vidyalay|hospital|mandir|temple|institute|university|"
                         r"trust|ashram|stadium|park)\s*$")
# "from Abhinandan Singh house to Sushil Singh house": a bare name + house, only between connecting words
_BARE = re.compile(r"(?i)(?<![A-Za-z])(?:house|home|ghar|makan|makaan|residence)(?![A-Za-z])"
                   r"(?!\s*(?:building|bldg|no\b|number|complex|hold|tax|keeping|wise|type|\d))")
_BARE_BEFORE = frozenset("from to via and towards toward near upto up till se tak va v evam aur of".split())
_HOUSE_MOD = frozenset("""
guest rest power pump pumping ware store circuit club court light custom customs dak inspection staff toll green
boat slaughter meter switch control generator engine play sports farm animal excise nursing shelter officers officer
transit quarantine remand night field forest tree glass coffee tea ice cold print press opera summer town work
block clock ginning boiler battery panel packing poly net shade seed cattle poultry dog mortuary dead dharamshala
community council assembly parliament raj governor state vip hostel boys girls mess screen safe full open medical
tube well tubewell water light post tax trade ginning weigh way gate guard security watch round bus tram ware
bijli barat baraat dak pani tanki chungi murda shav kanji jal vishram atithi samudayik janj mahila yuvak mandal
vidyut panchayat pashu dharam dharm shamshan kabristan railway station thana chowki school college hospital
correctional children child care rescue nari bal vridh vriddha juvenile destitute beggar beggars after welfare
senior citizen citizens orphan widow working women girls boys students nurses doctors teachers model sample
publishing fashion steak ale public private own his her their every pucca kutcha kaccha kachha pakka mud damaged
burnt each single double first second last same said above existing type quarter quarters cm pm dm sp dc sdm ro
""".split())
_KIN = frozenset("kin putra putri pita patni pati".split())  # "kin" stands for s/o, w/o, d/o (see `spans`)
_KIN_RE = re.compile(r"(?i)(?<![A-Za-z])[swd]/o(?![A-Za-z])")
_PLACE_END = re.compile(r"(?i)(?:pur|pura|puram|puri|nagar|garh|ganj|gunj|abad|kot|patnam|palli|pally|pet|peta|giri|"
                        r"sahib|dham|wara|wada|khera|kheda|gaon|city|rangam|sailam|kakulam|perumbudur)$")


def _low(t: str) -> str:
    return t.lower().strip(".'")


def _is_word(t: str) -> bool:
    return t[:1].isalpha()


def _forward(s: str, pos: int, limit: int = 4) -> tuple[int, int, list[str]] | None:
    """The name starting at `pos`: (start, end, tokens) or None. Leading honorifics and roles are skipped (kept in
    the text or absorbed: an honorific is masked with the name, a role is left)."""
    toks = [(m.group(0), m.start() + pos, m.end() + pos) for m in _TOKEN.finditer(s[pos:pos + 90])]
    i = 0
    while i < len(toks) and _is_word(toks[i][0]) and _low(toks[i][0]) in _ROLE:
        i += 1  # "house of Sarpanch Ramesh Kumar": the office stays
    start = toks[i][1] if i < len(toks) else None
    name: list[tuple[str, int, int]] = []
    run = 0
    while i < len(toks):
        t = toks[i][0]
        if not _is_word(t):
            if t == "." and name and len(name[-1][0].rstrip(".")) <= 2:  # an initial's dot: "S. Harcharan"
                i += 1
                continue
            break
        lw = _low(t)
        if lw in _HON_TOKEN and not [n for n in name if _low(n[0]) not in _HON_TOKEN]:
            name.append(toks[i])
            i += 1
            continue
        if lw in _KIN and name:  # "Ramesh s/o Suresh": the father's name is a name too
            name.append(toks[i])
            i += 1
            run = 0
            continue
        if lw in _STOP or lw in _ROLE:
            break
        name.append(toks[i])
        i += 1
        run += 1
        if run >= limit:
            break
    while name and _low(name[-1][0]) in _KIN:
        name.pop()
    real = [n for n in name if _low(n[0]) not in _HON_TOKEN and _low(n[0]) not in _KIN]
    if start is None or not real:
        return None
    return start, name[-1][2], [n[0] for n in real]


def _backward(s: str, end: int, limit: int = 4) -> tuple[int, int, list[str]] | None:
    """The name ending at `end` (just before "ke ghar" / "'s house"): scanned back to the previous stop word."""
    lo = max(0, end - 80)
    toks = [(m.group(0), m.start() + lo, m.end() + lo) for m in _TOKEN.finditer(s[lo:end])]
    if lo > 0 and toks and toks[0][1] == lo:
        toks = toks[1:]  # a word cut by the window
    name: list[tuple[str, int, int]] = []
    run = roles = 0
    hit_stop = lo == 0
    for t, a, b in reversed(toks):
        if not _is_word(t):
            if t == "." and name:
                continue
            hit_stop = True
            break
        lw = _low(t)
        if lw in _HON_TOKEN:
            name.append((t, a, b))
            continue
        if lw in _KIN and name:
            name.append((t, a, b))
            run = 0
            continue
        if lw in _ROLE and not name and roles < 2:
            roles += 1  # "Raghav Ram Kotedar ke ghar": the office stays, the name before it is the person
            end = a
            continue
        if lw in _STOP or lw in _ROLE:
            hit_stop = True
            break
        if run >= limit:
            break
        name.append((t, a, b))
        run += 1
    else:
        hit_stop = True  # ran to the start of the title
    while name and _low(name[-1][0]) in _KIN:
        name.pop()
    real = [n for n in name if _low(n[0]) not in _HON_TOKEN and _low(n[0]) not in _KIN]
    if not real:
        return None
    if not hit_stop and not any(_low(n[0]) in _KIN for n in name):  # no boundary found: the two nearest words
        keep = real[:2]
        name = [n for n in name if n[1] >= keep[-1][1]]
        real = keep
    start = min(n[1] for n in name)
    return start, max(n[2] for n in name), [n[0] for n in reversed(real)]


def _person(tokens: list[str]) -> bool:
    low = [_low(t) for t in tokens]
    if any(t in _NOT_PERSON or t in _PLACE for t in low):
        return False
    if all(len(t) <= 1 for t in low):
        return False
    if all(t.isupper() and len(t) <= 5 for t in tokens) and not all(c.isupper() or not c.isalpha() for c in "".join(tokens)):
        return False
    return not all(t in _STOP or t in _ROLE for t in low)


def _office_holder(s: str, a: int, b: int) -> bool:
    """The name is an office holder's, named with the office ("official residence of Shri X, Minister for ..."):
    a public official in an official capacity, not a private person."""
    return bool(re.match(r"[\s,(-]*(?:hon'?\s?ble\s+)?(?:minister|mla|mlc|m\.?p\.?\b|chief\s+minister|governor|speaker|"
                         r"mantri|vidhayak|sansad)", s[b:b + 40], re.I)) or bool(
        re.search(r"(?i)(?:official\s+residence\s+of|minister|governor)\s*(?:shri|sri|smt\.?|dr\.?)?\s*$", s[max(0, a - 40):a]))


def spans(title: str) -> list[tuple[int, int]]:
    """The character spans of `title` that hold a private person's name."""
    s = _KIN_RE.sub("kin", title or "")  # same length, so the spans fit the title
    if not s or MARKER in s and not re.search(r"(?i)house|ghar|shri|sri|smt|makan|khet", s.replace(MARKER, "")):
        return []
    out: list[tuple[int, int]] = []
    mixed = not (s.isupper() or s.islower())

    def acronym(tokens: list[str]) -> bool:  # "land of NHAI", "nursing home of GMCH Jammu" in a mixed-case title
        return mixed and tokens[0].isupper() and len(tokens[0].strip(".")) >= 3

    for m in _OF.finditer(s):
        if _OF_GUARD.search(s[max(0, m.start() - 14):m.start()]) or s.startswith(MARKER, m.end()):
            continue
        f = _forward(s, m.end())
        # "land of NHAI", "field of PWD Division": an acronym after land / field / plot is a body; after house /
        # residence / shop it is a person's initials ("house of CSP Chaudhary")
        body = bool(re.match(r"(?i)land|fields?|plots?|farm", m.group(0).strip())) and f and acronym(f[2])
        if f and _person(f[2]) and not body and not _office_holder(s, f[0], f[1]):
            out.append((f[0], f[1]))
            plural = bool(re.match(r"(?i)(?:houses|homes|residences|shops|fields|plots)\b", m.group(0).strip()))
            pos, more = f[1], 0
            while plural and more < 4:  # "the houses of A, B and C"
                sep = re.match(r"\s*(?:,\s*(?:and\s+)?|and\s+|&\s*)", s[pos:])
                nxt = _forward(s, pos + sep.end()) if sep else None
                if not nxt or not _person(nxt[2]):
                    break
                out.append((nxt[0], nxt[1]))
                pos, more = nxt[1], more + 1
    for rx in (_KE, _POSS):
        for m in rx.finditer(s):
            b = _backward(s, m.start())
            if b and _person(b[2]) and not acronym(b[2]):
                out.append((b[0], b[1]))
    for m in _BARE.finditer(s):
        if any(a <= m.start() <= b + 1 for a, b in out):
            continue
        b = _backward(s, m.start(), limit=3)
        if not b or not _person(b[2]) or acronym(b[2]):
            continue
        low = [_low(t) for t in b[2]]
        before = _TOKEN.findall(s[max(0, b[0] - 12):b[0]])
        if any(t in _HOUSE_MOD for t in low) or all(t in _DEITY for t in low) or max(len(t) for t in low) < 4:
            continue
        if not before or _low(before[-1]) not in _BARE_BEFORE and before[-1] not in (",", "&") \
                and not before[-1].isdigit():
            continue  # only "from / to / via / and X house" or after a house number: else a building's own name
        out.append((b[0], b[1]))
    for m in _HON_RE.finditer(s):
        if any(a <= m.start() < b for a, b in out):
            continue
        f = _forward(s, m.end(), limit=3)
        if not f:
            continue
        toks = f[2]
        low = [_low(t) for t in toks]
        hon = _low(m.group(0).strip())
        nxt = []
        for am in _TOKEN.finditer(s[f[1]:f[1] + 40]):  # a place word within three words: "... Girls Middle School"
            w = _low(am.group(0))
            if not _is_word(am.group(0)) or w in _STOP and w not in _PLACE or len(nxt) >= 3:
                break
            nxt.append(w)
        around = s[max(0, m.start() - 30):f[1] + 40]
        if any(t in _PLACE or t in _NOT_PERSON for t in low) or any(w in _PLACE for w in nxt):
            continue
        if _HON_BEFORE.search(s[max(0, m.start() - 14):m.start()]):
            continue  # "PM Shri" schools, "School Shri Ranbir ..."
        if hon in _SOFT_HON and (low[0] in _DEITY or any(t in _DEITY for t in low[1:]) and len(low) <= 2
                                 or len(low) < 2 or any(_PLACE_END.search(t) for t in low)):
            continue  # Shri Ram, Sri Karanpur, Sri Ganganagar, Sri Vijaya Puram: a deity or a town
        if _PUBLIC.search(" ".join(toks)) or _OFFICE.search(around):
            continue
        if len(low) == 1 and (len(low[0]) < 4 or low[0] in _DEITY):
            continue
        out.append((m.start(), f[1]))
    out.sort()
    merged: list[tuple[int, int]] = []
    for a, b in out:
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(b, merged[-1][1]))
        else:
            merged.append((a, b))
    return merged


def mask(title):
    """`title` with every private person's name replaced by the marker; anything else unchanged. Idempotent."""
    if not isinstance(title, str) or not title:
        return title
    sp = spans(title)
    if not sp:
        return title
    out, last = [], 0
    for a, b in sp:
        out.append(title[last:a])
        out.append(MARKER)
        last = b
    out.append(title[last:])
    return re.sub(rf"(?:{re.escape(MARKER)}[\s,]*){{2,}}", MARKER + " ", "".join(out)).replace(MARKER + " .", MARKER + ".")


def masked(title) -> bool:
    return isinstance(title, str) and bool(spans(title))


def mask_tree(obj, keys=("title", "Title", "work_description", "Work Description", "description", "name")):
    """A copy of a JSON-like object with `mask` applied to the title-like string fields (any depth)."""
    if isinstance(obj, dict):
        return {k: (mask(v) if k in keys and isinstance(v, str) else mask_tree(v, keys)) for k, v in obj.items()}
    if isinstance(obj, list):
        return [mask_tree(x, keys) for x in obj]
    return obj


def mask_export(obj, *, every_title: bool = False, stats: dict | None = None):
    """The citizen export's gate for tender titles: a copy of `obj` with `mask` applied to the `title` (and each
    language of `title_plain`, contract 2.33) of every tender-like object (a dict with `tender_id`), or to every
    `title` / `name` when `every_title` (the tenders/ files, and the cards of records made from a tender). The store
    is masked already; this is the last line."""
    st = stats if stats is not None else {}

    def fix(v):
        m = mask(v)
        if m != v:
            st["titles"] = st.get("titles", 0) + 1
        return m

    def walk(o, tender=False):
        if isinstance(o, dict):
            t = tender or every_title or "tender_id" in o
            return {k: (fix(v) if t and k in ("title", "name") and isinstance(v, str)
                        else {lk: (fix(lv) if isinstance(lv, str) else lv) for lk, lv in v.items()}
                        if t and k == "title_plain" and isinstance(v, dict) else walk(v, tender)) for k, v in o.items()}
        if isinstance(o, list):
            return [walk(x, tender) for x in o]
        return o

    return walk(obj)

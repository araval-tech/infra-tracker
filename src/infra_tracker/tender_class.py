"""What a tender is: kind of work and contract mode, from its title (and CPPP detail fields).

One classifier for the whole backend (EMD calibration, cost rules, timeline) and the export, so a
consultancy tender is never mistaken for the works contract it supervises:

- kind: civil_works | consultancy | fee_plaza | maintenance | other
- mode: the tender's own contract mode: EPC | HAM | BOT | DBFOT | TOT | consultancy | other
- project_mode: for consultancy (IE/AE/DPR/supervision), the mode of the project it serves when the title says
  it ("IE services ... on BOT mode" -> mode "consultancy", project_mode "BOT"); None otherwise
- mode_label: what to show, e.g. "Consultancy · project BOT", "HAM"
"""

from __future__ import annotations

import re

KINDS = ("civil_works", "consultancy", "fee_plaza", "maintenance", "other")
MODES = ("EPC", "HAM", "BOT", "DBFOT", "TOT", "consultancy", "other")

# Unambiguous consultancy wording: Independent/Authority's Engineer, supervision consultant, DPR, "CS for ..."
_CONSULT = re.compile(
    r"\bie services?\b|\bindependent engineer|authority.?s? engineer|\bae services?\b|\bae for\b|\bcs (?:for|as|of)\b|"
    r"consultancy services?|consulting services?|consultant services?|supervision consultan|\bsc for\b|"
    r"\bpmc\b|project management consult|proof check|\bdpr\b|detailed project report|feasibility (?:study|report)|"
    r"^\s*consultan", re.I)
_CONSULT_WEAK = re.compile(r"consultan|\bsupervision\b", re.I)
_FEE = re.compile(r"user fee|fee plaza|toll plaza|fee collection|collection of (?:user )?fee|\betc\b", re.I)
_MAINT = re.compile(r"maintenance|\bo\s*&\s*m\b|\bo and m\b|oand m|\bonm\b|operation and maintenance|\bstmc\b|"
                    r"rectification|overlay|repair|renewal|plantation|incident management|look and feel|pothole|"
                    r"strengthening|horticulture|cleaning|upkeep", re.I)
_CIVIL = re.compile(r"lan(?:e|ing)|\b[2468]\s?L\b|widening|construction|flyover|bridge|bypass|expressway|underpass|\brob\b|\brub\b|"
                    r"interchange|junction improvement|tunnel|service road|corridor|greenfield|civil", re.I)


def contract_mode(title: str | None) -> str:
    """Mode words in a title: DBFOT | HAM | TOT | BOT | EPC | other (no consultancy logic)."""
    t = title or ""
    if re.search(r"\bdbfot\b", t, re.I):
        return "DBFOT"
    if re.search(r"\bham\b|hybrid annuity", t, re.I):
        return "HAM"
    if re.search(r"\btot\b|toll[- ]operate[- ]transfer", t, re.I):
        return "TOT"
    if re.search(r"\bbot\b|build[- ]operate", t, re.I):
        return "BOT"
    if re.search(r"\bepc\b|engineering,? procurement", t, re.I):
        return "EPC"
    return "other"


def tender_kind(title: str | None, detail: dict | None = None) -> str:
    """Coarse kind. Consultancy wording wins over the works it describes ("AE services for 4-laning ... on EPC").
    For works, the opening words decide between maintenance and civil works: 'Rectification works on the
    four-lane stretch…' is maintenance, 'Dev of 4/6L … and overlay of the existing road' is civil works."""
    t = title or ""
    detail = detail or {}
    cat = (detail.get("tender_category") or "").lower()
    prod = (detail.get("product_category") or "").lower()
    if _CONSULT.search(t):
        return "consultancy"
    if _FEE.search(t[:60]):
        return "fee_plaza"
    if _CONSULT_WEAK.search(t) or (cat == "services" and "consult" in prod):
        return "consultancy"
    if _FEE.search(t):
        return "fee_plaza"
    if _MAINT.search(t[:70]):
        return "maintenance"
    if _CIVIL.search(t) or prod.startswith("civil works"):
        return "civil_works"
    if _MAINT.search(t):
        return "maintenance"
    return "other"


def classify(title: str | None, detail: dict | None = None, project_mode_hint: str | None = None) -> dict:
    """{kind, mode, project_mode, mode_label} for one tender. `project_mode_hint` (e.g. a linked project's
    configured mode) is used for a consultancy tender whose title names no mode."""
    kind = tender_kind(title, detail)
    words = contract_mode(title)
    if kind == "consultancy":
        pm = words if words != "other" else (contract_mode(project_mode_hint) if project_mode_hint else "other")
        pm = None if pm == "other" else pm
        return {"kind": kind, "mode": "consultancy", "project_mode": pm,
                "mode_label": "Consultancy" + (f" · project {pm}" if pm else "")}
    return {"kind": kind, "mode": words, "project_mode": None, "mode_label": None if words == "other" else words}


def is_consultancy(title: str | None, detail: dict | None = None) -> bool:
    return tender_kind(title, detail) == "consultancy"


# ---------------------------------------------------------------------------
# Citizen tender view (all GePNIC portals): sector, simple kind, mode. Pure functions over the title and the
# detail page's category fields. RULES_VERSION is stored with each classification (tender_meta.rules_version);
# bump it when a rule changes so `tracker tenders classify` re-labels everything.
# ---------------------------------------------------------------------------

RULES_VERSION = "2026-12-04.1"  # 2026-12-04: Hindi road / bridge / works words; district cooling, data centres
SECTORS = ("road", "bridge", "metro", "rail", "other_transport", "non_transport")
TRANSPORT_SECTORS = SECTORS[:-1]
SIMPLE_KINDS = ("works", "consultancy", "om", "supply", "other")

_METRO = re.compile(r"\bmetro\b|\bmrts\b|\brrts\b|regional rapid|rapid transit|mass rapid|namo bharat|monorail", re.I)
_BRIDGE = re.compile(r"\bbridges?\b|\bfly ?-?overs?\b|\b(?:robs?|rubs?)\b|\bover ?bridge|\bunder ?bridge|\bunderpass|"
                     r"\b(?:l?vup|pup|svup)s?\b|\bviaducts?\b|\belevated (?:road|corridor|highway)|\bsubway|\bsetu\b|"
                     r"\bcauseway|\bfoot ?over ?bridge|\bfob\b|grade separat|"
                     # Hindi (Devanagari) titles, e.g. Chhattisgarh PWD's lists: bridge(s), setu, causeway; not "पुलिस"
                     r"पुल(?:ों|ो)?(?![\u0900-\u097F])|सेतु|रपटा", re.I)
_RAIL = re.compile(r"\brail(?:way)?s?\b|\brly\b|freight corridor|\bdfc\b|high[- ]speed rail|bullet train|\bsiding\b|"
                   r"gauge conversion|\bohe\b|rolling stock|\bwagons?\b|locomotive|railway station|new (?:bg )?line\b", re.I)
_ROAD = re.compile(r"\broads?\b|\bhighways?\b|\bn\.?h\.?[\s\-–.]*(?:no\.?\s*)?\d|\bs\.?h\.?[\s\-–.]*(?:no\.?\s*)?\d|\bmdr\b|"
                   r"\bodr\b|\bexpressway|carriageway|\bpavement|bituminous|black ?top|\bb\.?t\.?\b|\bwbm\b|\bgsb\b|"
                   r"\bc\.?c\.? road|interlock|paver|(?:\b|\d)lan(?:e|es|ing)\b|\b\d\s*-?\s*l\b|widening|\bby-?pass|chainage|"
                   r"\bkm\.?\s*\d|footpath|junction improvement|traffic|road safety|crash barrier|signage|\bmarg\b|"
                   r"\bpath\b|pmgsy|cmgsy|\btunnel|service road|slip road|\bkerb|road marking|thermoplastic|pothole|"
                   r"patch ?work|\bstreet\b|\bghat\b|\bculverts?\b|\btoll\b|fee plaza|user fee|\bdpr\b.*\b(?:corridor|nh)\b|"
                   r"\bm/r\b|motor road|\bmotar\b|\brd\.? ?\d|"
                   # Hindi: road (marg, sadak, rod), culvert, widening, bituminous surfacing
                   r"मार्ग|सड़क|सडक|रोड(?![\u0900-\u097F])|पुलिया|चौड़ीकरण|चौडीकरण|डामरीकरण", re.I)
_OTHER_TRANSPORT = re.compile(r"bus (?:stand|station|terminal|terminus|depot|shelter|stop|queue|bay|port)s?\b|\bisbt\b|"
                              r"\bbrts\b|ropeway|cable car|\bparking\b|car park|truck terminal|transport (?:nagar|hub)|"
                              r"multi ?-?modal|\bmmlp\b|e-?bus|electric bus|charging station|cycle track", re.I)
_BUILDING = re.compile(r"\bbuildings?\b|\bhospital|\bschool|\bcollege|\bhostel|\bquarters?\b|\boffices?\b|\bauditorium|"
                       r"\bstadium|\bcourt\b|\btoilets?\b|\banganwadi|\bbhawan|\bbhavan|\bresiden|\bmuseum|\blibrary|"
                       r"\bhalls?\b|\bkitchen|\bwards?\b|\bjail|\bprison|\bpolice station|\bwater supply|\bsewer|\bsewage|"
                       r"\bdrinking water|\bpipe ?line|\btube ?wells?|\bbore ?wells?|\bcanal|\birrigation|\bdam\b|\bponds?\b|"
                       r"\btanks?\b|\bpark\b|\bgarden|\bcrematori|\bshamshan|\bgaushala|\bshops?\b|\bcomplex\b|"
                       r"\bvidyalaya|\buniversity|\bclinic|\bdispensar|\bphc\b|\bchc\b|\bsolar|\binternal electri|"
                       r"\blifts?\b|\bair ?condition|\bhvac|\bfurniture|\bcomputers?\b|\bstationery|\bsoftware|\bcctv|"
                       r"\bfire fighting|\btemple|\bmandir|\bcommunity|\bhousing|\bflats?\b|\bguest ?house|\bcircuit house|"
                       r"\bwarehouse|\bgodown|\bboundary wall|\bmedical|\bnursing|\bpanchayat ghar|\bstaff\b|"
                       r"\bdistrict cooling|\bcooling (?:system|plant)|\bdata cent(?:re|er)|"
                       # Hindi: school, hostel, hospital, anganwadi, toilet (not "bhavan": PWD's own name is
                       # "lok nirman vibhag (bhavan / sadak)")
                       r"विद्यालय|छात्रावास|अस्पताल|आंगनबाड़ी|आंगनबाडी|शौचालय", re.I)

_PRODUCT_SECTOR = (("bridge", "bridge"), ("road", "road"), ("highway", "road"), ("railway", "rail"), ("rail", "rail"),
                   ("metro", "metro"))
_PRODUCT_NON_TRANSPORT = re.compile(r"building|water|irrigation|sewer|electrical|furniture|computer|medical|health|"
                                    r"textile|chemical|housekeeping|security|catering", re.I)


def _first(pat: re.Pattern, text: str) -> int | None:
    m = pat.search(text)
    return m.start() if m else None


def sector(title: str | None, detail: dict | None = None, org_sector: str | None = None) -> str:
    """road | bridge | metro | rail | other_transport | non_transport for one tender.

    Title words first (metro > building-before-transport > the org's metro/rail mandate > bridge > rail > road >
    other transport), then the detail page's Product Category ("Civil Works - Roads"), then the org's default
    sector (NHAI -> road), else non_transport. A building word before any transport word ("Construction of school
    building at Station Road") makes it non_transport."""
    detail = detail or {}
    t = " ".join(filter(None, [title, (detail.get("work_description") or "")[:300]]))
    t = " ".join(t.split())
    if _METRO.search(t):
        return "metro"
    transport_pos = [p for p in (_first(_BRIDGE, t), _first(_RAIL, t), _first(_ROAD, t), _first(_OTHER_TRANSPORT, t))
                     if p is not None]
    building_pos = _first(_BUILDING, t)
    if building_pos is not None and (not transport_pos or building_pos < min(transport_pos)):
        return "non_transport"
    if org_sector in ("metro", "rail"):
        return org_sector
    for pat, sec in ((_BRIDGE, "bridge"), (_RAIL, "rail"), (_ROAD, "road"), (_OTHER_TRANSPORT, "other_transport")):
        if pat.search(t):
            return sec
    prod = (detail.get("product_category") or "").lower()
    for word, sec in _PRODUCT_SECTOR:
        if word in prod:
            return sec
    if prod and _PRODUCT_NON_TRANSPORT.search(prod):
        return "non_transport"
    if org_sector in TRANSPORT_SECTORS:
        return org_sector
    return "non_transport"


_SUPPLY = re.compile(r"^\W*(?:e-?tender\s+(?:for|of)\s+)?(?:the\s+)?(?:supply|procurement|purchase)\b|"
                     r"\b(?:supply|procurement|purchase) of\b|rate contract for (?:the )?supply", re.I)
_SUPPLY_WORKS = re.compile(r"supply,? (?:and |& )?(?:install|fix|lay|erect)|\bsitc\b|supply,? installation", re.I)
_OM = re.compile(r"operation (?:and|&) maintenance|\bo\s*&\s*m\b|\bo and m\b|\bomt\b|routine maintenance|annual maintenance|"
                 r"ordinary maintenance|\bamc\b|comprehensive maintenance|upkeep|housekeeping|cleaning|sweeping|\btoll\b|"
                 r"user fee|fee plaza|fee collection|incident management|\bstmc\b|short term maintenance|\bmanning\b|"
                 r"operation of\b|\bpatrolling\b|rate contract|संधारण|अनुरक्षण|रखरखाव", re.I)
_WORKS = re.compile(r"construct|\bworks?\b|repair|improvement|widening|strengthening|renewal|rehabilitat|upgrad|"
                    r"\bproviding\b|\blaying\b|restoration|reconstruct|development of|\bbuilding\b|special repairs|"
                    r"\bp/?l\b|\bmaking\b|\bfixing\b|\berection\b|\bdpr\b|installation|commissioning|\b[racm]/[rioa]\b|\brrd\b|"
                    r"damage|\bspl\.? repair|निर्माण|मरम्मत|रिपेयर|सुधार|कार्य", re.I)


# Maintenance of an existing road (2026-11-25): overlay / SMA / periodic renewal / renewal coat / micro-surfacing /
# rectification / pothole / maintenance / O&M anywhere in the first 80 characters, or repair(s) / special repairs /
# renewal leading a road title (first 40 characters), before any construction words: maintenance (simple kind `om`),
# never a re-tender of the works contract even "at Risk and Cost of Contractor" (enrich_extract.tender_events).
_MAINT_STRONG = re.compile(r"periodic\s+renewals?|renewal\s+coat|overlay\w*|\bsma\b|stone\s+matrix|micro[- ]?surfac\w*|"
                           r"rectification|maintenance|\bo\s*&\s*m\b|\bo\s+and\s+m\b|\bonm\b|pot\s*holes?", re.I)
_MAINT_WEAK = re.compile(r"(?:special\s+)?repairs?\b|\brenewals?\b", re.I)
_BUILD_WORDS = re.compile(r"construct\w*|\bconst\.|development\s+of|\bdev\.?\s+of|laning|widening|"
                          r"new\s+(?:road|bridge|building)|\bbuilding\b|\b[2468]\s?-?L\b|4/6L|upgradation|improvement|"
                          r"extension|realignment|bypass|flyover|underpass|culvert|drain", re.I)


def is_maintenance(title: str | None, detail: dict | None = None) -> bool:
    """Maintenance / overlay / repair / renewal / SMA / periodic renewal / O&M of an existing asset (see above)."""
    t = title or ""
    if tender_kind(t, detail) == "consultancy":
        return False
    b = _BUILD_WORDS.search(t)
    bpos = b.start() if b else 10 ** 6
    m = _MAINT_STRONG.search(t[:80])
    if m and m.start() < bpos:
        return True
    w = _MAINT_WEAK.search(t[:40])
    return bool(w and w.start() < bpos and _ROAD.search(t) and not _BUILDING.search(t[:w.start() + 60]))


def simple_kind(title: str | None, detail: dict | None = None) -> str:
    """works | consultancy | om | supply | other.

    Consultancy (IE/AE/DPR/supervision, CPPP 'Services' + consultancy product) wins; then supply (goods: "Supply
    of ...", Tender Category 'Goods', but not supply-and-install works); then O&M (routine / annual maintenance,
    tolling, upkeep, rate contracts, and maintenance of an existing road: overlay, SMA, periodic renewal, repair /
    renewal leading the title; is_maintenance); then works (construction, strengthening, rehabilitation: capital
    works on the asset); else other (hiring of vehicles, surveys, events)."""
    detail = detail or {}
    t = title or ""
    cat = (detail.get("tender_category") or "").strip().lower()
    prod = (detail.get("product_category") or "").lower()
    k = tender_kind(t, detail)
    if k == "consultancy" or (cat == "services" and "consult" in prod):
        return "consultancy"
    if (_SUPPLY.search(t[:80]) and not _SUPPLY_WORKS.search(t)) or (cat == "goods" and not _WORKS.search(t)):
        return "supply"
    if k == "fee_plaza" or _OM.search(t[:90]) or is_maintenance(t, detail):
        return "om"
    if k in ("civil_works", "maintenance") or _WORKS.search(t) or cat == "works" or prod.startswith("civil"):
        return "works"
    return "other"


_FORM = (("item rate", "item_rate"), ("percentage", "percentage"), ("lump", "lump_sum"), ("fixed", "fixed_rate"),
         ("piece", "piece_work"), ("supply", "supply"), ("tender cum auction", "auction"), ("buy", "buy"),
         ("works", "works"), ("quality", "qcbs"), ("qcbs", "qcbs"), ("eoi", "eoi"))


def simple_mode(title: str | None, detail: dict | None = None) -> str:
    """The contract mode: the title's PPP / EPC words (classify()) when present, else the detail page's Form of
    Contract normalised (item_rate, percentage, lump_sum, ...), else 'other'."""
    detail = detail or {}
    m = classify(title, detail)["mode"]
    if m != "other":
        return m
    form = (detail.get("form_of_contract") or "").strip().lower()
    for word, key in _FORM:
        if word in form:
            return key
    return "other"


# ---------------------------------------------------------------------------
# Kind of work in plain words (2026-11-25, the project tender history, citizen contract 2.11): what a tender or
# contract does to the road, finer than simple_kind. One key per tender / award row, from its title.
# ---------------------------------------------------------------------------

WORK_TYPES = ("new_road", "widening", "upgrade", "concrete", "structure", "repair", "maintenance", "safety", "tolling",
              "consultancy", "supply", "other")
WORK_LABELS = {"new_road": "New road", "widening": "Widening", "upgrade": "Strengthening / upgrade",
               "concrete": "Concrete paving", "structure": "Bridge, flyover or underpass",
               "repair": "Repair / resurfacing", "maintenance": "Maintenance", "safety": "Safety, signs, lights",
               "tolling": "Toll collection", "consultancy": "Consultancy / supervision", "supply": "Supply",
               "other": "Other work"}

# concrete paving of the road itself: white topping, rigid pavement, PQC / DLC, cement-concrete pavement / road
# ("construction of road side concrete drain" is not)
_CONCRETE = re.compile(r"white\s*-?\s*topp?ing|rigid\s+pavement|\bpqc\b|pavement\s+quality\s+concrete|\bdlc\b|"
                       r"dry\s+lean\s+concrete|concreti[sz]ation|(?:cement\s+)?concrete\s+(?:pavement|carriageway|road)\b|"
                       r"cement\s+concrete\s+(?:overlay|surfac\w*)|\bc\.?\s?c\.?\s+(?:pavement|road)\b", re.I)
_SAFETY_WORK = re.compile(r"road\s+safety|black\s*-?\s*spots?|crash\s+barriers?|accident|high\s+fatality|signages?|"
                          r"road\s+markings?|thermoplastic|street\s*-?\s*light\w*|lighting|\bccms\b|look\s+and\s+feel", re.I)
_REPAIR_WORK = re.compile(r"overlay\w*|\bsma\b|stone\s+matrix|resurfac\w*|renewal|repairs?\b|rectification|pot\s*holes?|"
                          r"patch\w*|micro[- ]?surfac\w*|bituminous|\bdbm\b|\bbc\b|restoration|damaged", re.I)
_MAINT_WORK = re.compile(r"maintenance|\bo\s*&\s*m\b|\bo\s+and\s+m\b|\bonm\b|\bomt\b|incident\s+management|upkeep|"
                         r"\bamc\b", re.I)
_STRUCT_WORK = re.compile(_BRIDGE.pattern + r"|\binterchange|\btrumpet|\bclover\s?leaf|grade\s+separator", re.I)
_WIDEN_WORK = re.compile(r"(?:\b|\d)(?:2|4|6|8|two|four|six|eight)\s*-?\s*(?:/\s*\d\s*-?\s*)?lan(?:ing|ning)\b|"
                         r"\b[2468]\s?/?[2468]?\s?L\s+(?:of|from|with)\b|widening|capacity\s+augmentation|"
                         r"(?:to|into)\s+(?:2|4|6|8|two|four|six|eight)(?:\s*/\s*\w+)?[\s-]*(?:lanes?\b|L\b)", re.I)
_NEW_WORK = re.compile(r"green\s*-?\s*field|new\s+(?:road|alignment|highway|expressway|link)|"
                       r"construction\s+of\s+(?:\S+\s+){0,5}?(?:expressway|highway|bypass|corridor)\b|"
                       r"access[- ]controlled|\bbypass\b|\bexpressway\b", re.I)
_UPGRADE_WORK = re.compile(r"strengthening|up\s*-?\s*gradation|upgrading|improvement|rehabilitat\w*|reconstruct\w*|"
                           r"balance\s+work", re.I)


def work_type(title: str | None, detail: dict | None = None) -> str:
    """One of WORK_TYPES for a tender or award title.

    In order: consultancy (IE / AE / DPR / supervision); toll collection (user fee / fee plaza, early in the title);
    concrete paving anywhere (white topping, rigid pavement, PQC); supply (goods); safety, signs and lights early in
    the title (black spots, road safety, crash barriers, street lighting); then repair / resurfacing (overlay, SMA,
    rectification, repair) vs maintenance (annual / routine maintenance, O&M, incident management) for maintenance of
    an existing road (is_maintenance, or maintenance words leading the title); then the first of bridge / flyover /
    underpass, widening (N-laning, widening, capacity augmentation, "to two-lane") and new road (greenfield, bypass,
    expressway); else strengthening / upgrade (strengthening, upgradation, improvement, rehabilitation); else other.
    "Strengthening and Upgradation of existing Four Lane Ahmedabad-Godhra Highway" is an upgrade, not widening."""
    t = " ".join((title or "").split())
    detail = detail or {}
    sk = simple_kind(t, detail)
    if sk == "consultancy":
        return "consultancy"
    if _FEE.search(t[:90]) and not _CONCRETE.search(t):
        return "tolling"
    if _CONCRETE.search(t):
        return "concrete"
    if sk == "supply" and not _SAFETY_WORK.search(t[:60]):
        return "supply"
    if _SAFETY_WORK.search(t[:60]):
        return "safety"
    m_rep, m_maint = _REPAIR_WORK.search(t[:90]), _MAINT_WORK.search(t[:90])
    b = _BUILD_WORDS.search(t)
    bpos = b.start() if b else 10 ** 6
    lead = min((m.start() for m in (m_rep, m_maint) if m), default=10 ** 6)
    if is_maintenance(t, detail) or (lead < bpos and lead < 40):
        if m_rep and (not m_maint or m_rep.start() <= m_maint.start()):
            return "repair"
        return "maintenance"
    firsts = [(m.start(), k) for k, rx in (("structure", _STRUCT_WORK), ("widening", _WIDEN_WORK), ("new_road", _NEW_WORK))
              if (m := rx.search(t))]
    if firsts:
        return min(firsts)[1]
    if _UPGRADE_WORK.search(t):
        return "upgrade"
    if sk == "om":
        return "maintenance"
    if sk == "supply":
        return "supply"
    return "other"

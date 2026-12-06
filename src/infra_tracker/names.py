"""Company, or possibly a person? The one rule for contractor / builder names.

The project stores and publishes no names of individuals. Award lists, the NHAI Data Lake's PMIS layers and tender
results name whoever won a contract, and for small works that is often a proprietor under his or her own name
("M/s Ramesh Kumar", "Shri B. Murugan", "K. Mohan Reddy"). `classify` decides, from the text alone:

  company     the name carries a company word (Ltd, Pvt, LLP, Infra, Constructions, Engineers, Projects, Builders,
              Corporation, JV, & Co, Associates, Enterprises ...), is a public body (PWD, Govt., Authority), is a
              known firm's trade name (L&T, Afcons, J Kumar ...) or a short all-capitals abbreviation (MBL, PCPL)
  individual  anything else that is a name: it MAY be a person, so it is withheld. Also a company name that carries
              a person beside it ("... Associates - Thiru G. M.", "X Const, Mr. J. K. T."), and a joint venture one
              of whose partners reads as a person ("Ramesh Kumar - RKC Infrabuilt Pvt Ltd (JV)")
  none        no contractor at all (blank, NA, "not appointed", "Job split in 17 stretches", a bare number)

"M/s" proves nothing: "M/s Ramesh Kumar" is an individual, "M/s RKC Infrabuilt Pvt Ltd" a company.

Users: every ingest that stores a contractor (`stored`: the value to keep, a withheld name becoming the constant
`MARKER`, which carries nothing of the name so it cannot be reversed), and the citizen export's last gate
(`sanitize_tree`), which withholds on every contractor-like field and removes every known withheld name from every
exported string. The app's own rule (scripts/prepare-data.mjs `companyName`) is a second line of defence.
"""
from __future__ import annotations

import re

MARKER = "[name withheld]"  # what the DB keeps instead of a possible individual's name (constant: not reversible)
PUBLIC_TEXT = "name withheld (may be an individual)"  # what a reader sees (strings: contractor.withheld)

_STRONG = r"ltd|limited|pvt|private|llp|llc|inc|gmbh|plc|corporation|corpn|corp|company|companies"
# a word only a firm or a public body carries (spelling slips of the lists included)
_WORDS = (
    _STRONG + r"|jv|j\s?\.\s?v|j\sv|joint\s*v[ae]nture|jointventure|consortium|"
    r"infra\w*|construction\w*|constn|const|con?s?tr\w{0,3}c?t?\w{0,3}ion\w*|engineer\w*|engg|engicon|"
    r"builders?|buil[dt]\s?(?:con|tech|up)|projects?|co|enterpri[sc]es{1,2}|ent\w?prises|interprises|"
    r"ass?oc\w*ates?|assiciates|industries|agency|agencies|contractors|group|developers?|tunnelway|exports?|works|"
    r"structures?|struct|technocrats?|roadways|roadlines|highways?|india|bridge\w*|services|sons|brothers|bros|"
    r"consultants?|con?sultants?|consultancy|surveyors?|traders?|trading|international|earth\s?moo?vers?|borewell|"
    r"crushers?|solutions?|systems?|technolog\w+|(?:hi(?:gh)?|geo|info|rail|min|flori)-?tech|tech|condev|"
    r"foundation|plantation|specialities|dwellers|cooperative|society|"
    r"govt|government|pwd|department|deptt?|division|nigam|board|undertaking|authority|municipal\w*|railways?|"
    r"metro|state|power|steel|metals|automation|transport\w*|piling|lab|management|electricals?|express|firm|rcd|circle|"
    r"enterprise|concrete|cement|minerals?|mining|granites?|logistics|equipments?|machinery|fabricators?|housing|"
    r"realty|estates?|ventures?|holdings|commercial|pavers?|markers|earthmovers|buildcon|buidcon|aircon|hydro"
)
_COMPANY = re.compile(rf"(?<![A-Za-z])(?:{_WORDS})(?![A-Za-z])|&\s*co\b", re.I)
_STRONG_RE = re.compile(rf"(?<![A-Za-z])(?:{_STRONG})(?![A-Za-z])", re.I)
_JV = re.compile(r"(?<![A-Za-z])(?:jv|j\s?\.\s?v|j\sv|joint\s*v[ae]nture|jointventure|consortium)(?![A-Za-z])", re.I)
_NONE = re.compile(r"^(?:-+|\d[\d\s.,/-]*|n\.?/?a\.?|nil|null|none|unknown|tbd|not\s+a\w+|to\s+be\b.*|yet\s+to\b.*|"
                   r"(?:job|work)\s+(?:is\s+)?split\w*\b.*|dpr\s+is\b.*|tender\s+\w+|in\s*house|departmental\w*)$", re.I)
_MS = re.compile(r"^\s*(?:m\s*\.?\s*/\s*s|ms(?=\s+[A-Z])|messrs)[\s.,:-]*", re.I)
# a title only a person carries (Shri / Sri / Shree without a dot also open firm names, "Sri Durga Constructions")
_HONORIFIC = re.compile(r"(?:(?<![A-Za-z])|(?-i:(?<=[a-z])(?=[A-Z])))(?:(?:mr|mrs|smt|thiru|tmt|kumari)\b\.?|"
                        r"(?:shri|sri|shree|sree|sh|dr|lt|er|prop)\.|proprietor\b)\s*(?=[A-Za-z])", re.I)
_SOFT_HONORIFIC = re.compile(r"^(?:shri|sri|shree|sree)\b\.?\s*", re.I)
# initials and a name: "K. Mohan Reddy", "M G Arunkumar", "A.Kamaraj", "CP ARORA", "B.P.MODI"
_INITIALS = re.compile(r"^(?:(?:[A-Z]\.\s?|[A-Z]\s){1,4}|[A-Z]{2,3}\s)[A-Z][A-Za-z]{2,}(?:\s+[A-Z][A-Za-z.]*){0,3}$")
_PERSON_TOKENS = frozenset("""
kumar singh sharma reddy agrawal agarwal aggarwal agarwala agrawalla gupta jain shah patel lal ram raj ravi ali khan das
rao modi yadav verma mishra pandey tiwari chaudhary choudhary chouhan chauhan thakur nair menon pillai iyer naidu goud
gowda shetty patil pawar deshmukh kulkarni joshi mehta bansal goyal mittal singhal garg saxena srivastava sinha roy
ghosh bose dutta sen paul mahanta kalita bora gogoi deka pradhan panda sahu sahoo mohanty nayak behera swain murugan
kannan rajan krishna krishnan mohan suresh ramesh mahesh dinesh rajesh mukesh naresh sanjay vijay ajay amit anil sunil
ashok vinod gaurav jitendra ravindra rajendra mahendra narendra surendra jagdish subhash prakash chand chandra kishore
prasad mohammad mohammed md abdul ahmed hussain sheikh shaikh godara mahajan arora kapoor khanna malhotra sethi bhatia
""".split())
# trade names of firms that carry no company word (large builders, rolling-stock makers, public undertakings)
KNOWN_FIRMS = frozenset("""
l&t|larsen & toubro|larsen and toubro|larsen & tourbo|larsen|afcons|ncc|systra|alstom|alstom transport|beml|j kumar
rvnl|siemens|crrc|itd|itd cem|itd cementation|stec|apco|ceigall|ircon|ircon international|kec|kec international|rahee
simplex|paras|paras railtech|ranjit|ranjit buildcon|ayesa|bombardier|bombardier transportation|dilip buildcon|dbl
kalpataru|meil|megha|rites|aecom|aarvee|ahluwalia|ksm|sp singla|tata|titagarh|urcc|urc|voestalpine|ceg|eta|gawar
himcon|hcc|gammon|gril|gr infra|pnc|knr|ashoka|ashoka buildcon|montecarlo|madhucon|navayuga|soma|isolux|sadbhav
welspun|lanco|il&fs|itnl|mbl|jmc|jspl|jindal|jindal steel|arcelormittal|sail|godrej|hitachi|hyundai rotem|samsung
toyota|motorola|honeywell|blue star|texmaco|vossloh|pandrol rahee|schwihag|strabag|stup|sucg|smec|egis|meinhardt
ardanuy|deloitte|bureau veritas|rina|certifer|linxon|hfcl|isgec|jakson|sterling & wilson|sterling and wilson|vascon
nyati|evrascon|gulermak|gülermak|kpil|sam|mitsui|mmrc|mpmrcl|msrdc|mahametro|umtc|dmrc|rsiil|necpl|vmcpl|hcpl|gdcl
pcpl|ssrpl|dilipbuildcon|reliance|adani|irb|vijay nirman|rithwik|cengrs|segmental|structcon|translink|colossus|geomardy|growever
phooltas|salasar|shivalaya|varaha|yashnand|dra|kcc|kmv|ktk|kpc|lkt|sew|rcc|bsr|panasonic|schindler|otis|dp jain|mcl
thales|ansaldo sts|fibcom|mcnally bharat|voltas|johnson lifts|canon fasteners|paytm payments bank|state bank of india
samsung sds|kalindee rail nirman|ahluwalia contracts|crrc zhuzou|crrc zhuzhou|zhuzhou crrc times electric|ardanuy ingenieria s.a
asis elektronik ve bilişim sistemleri a.ş|crrc zhuzhou on a subcontract from siemens|l&t smart world communication
""".replace("\n", "|").split("|")) - {""}
_TAIL = r"(?!(?:co|company|copany|sons?|bros|brothers|ass\w+|partners?|toubro|tourbo|wilson)\b)"
_PARTY_SPLIT = re.compile(rf"\s*(?:/|,|;|\+|\s[-–—]\s|–|—|\.-\s?|\)\s?-\s?|\bwith\b|\s(?:&|and)\s+{_TAIL})\s*", re.I)
_JV_SPLIT = re.compile(rf"\s*(?:/|,|;|\+|-|–|—|\bwith\b|\s?(?:&|\band\b)\s*{_TAIL})\s*", re.I)
_TRADE = re.compile(r"[,\s]*(?<![A-Za-z])(?:(?:govt|government|pwd|regd|registered|approved|civil|class)[\s.\-]*"
                    r"(?:[IVX1-5AB]{1,3}[\s.\-]*)?(?:approved\s*)?)+contractors?(?![A-Za-z])\.?", re.I)
_ACRONYM = re.compile(r"^[A-Z][A-Z&.\-]{1,7}$")
_PAREN = re.compile(r"[(\[]([^()\[\]]*)[)\]]?")
_PAREN_OK = re.compile(r"^(?:terminated|balance\s+work|india|i|p|lead\s*(?:partner|member)?|formerly\b.*|now\b.*|old|new|"
                       r"[\d\s.%/-]*)$", re.I)


def _norm(s) -> str:
    return re.sub(r"\s+", " ", str(s or "").replace("\xa0", " ").replace("Â", " ")).strip(" ,;.")


def _tokens(s: str) -> list[str]:
    return re.findall(r"[a-zà-ÿ]+", s.lower())


def _known(s: str) -> bool:
    k = re.sub(r"\s+", " ", re.sub(r"(?<=[A-Za-z])\.", " ", s).lower()).strip(" .,-")
    return k in KNOWN_FIRMS or re.sub(r"\s+", " ", s.lower()).strip(" .,-") in KNOWN_FIRMS


def _acronym(s: str) -> bool:
    """'MBL', 'PCPL', 'SCIW-RGBEL', 'KK-MB': capitals only, short, and not a common name ('RAVI', 'JAIN')."""
    t = s.strip(" .")
    return bool(_ACRONYM.match(t)) and t.lower() not in _PERSON_TOKENS and sum(c.isalpha() for c in t) >= 2


def _firm(part: str) -> bool:
    return bool(_COMPANY.search(part)) or _known(part) or _acronym(part)


def _person_like(part: str) -> bool:
    """One party of a name that reads as a person: a title, initials and a name, or words that are all common
    given names / surnames. A short trade name ('Gawar', 'DBL') is not person-like."""
    raw = _norm(_MS.sub("", part.strip()))
    p = _norm(_PAREN.sub(" ", _SOFT_HONORIFIC.sub("", raw)))
    if not p or _firm(p):
        return False
    toks = _tokens(p)
    if len(toks) >= 2 and all(t in _PERSON_TOKENS or len(t) == 1 for t in toks):
        return True
    if _INITIALS.match(p) and (any(t in _PERSON_TOKENS for t in toks) or _SOFT_HONORIFIC.match(raw)):
        return True
    return bool(_SOFT_HONORIFIC.match(raw)) and 1 <= len(toks) <= 4


def _paren_person(body: str) -> bool:
    """'Amrutha Constructions (Venkateswara Rao)', '... (R.K. Reddy) Lead Partner': a person named in brackets."""
    for m in _PAREN.finditer(body):
        c = _norm(_MS.sub("", m.group(1)))
        if not c or _PAREN_OK.match(c) or _firm(c):
            continue
        if re.search(r"[A-Za-z]{3}", c):
            return True
    return False


def classify(name) -> str:
    """'company' | 'individual' | 'none' (see the module text)."""
    s = _norm(name)
    if not s or MARKER in s or PUBLIC_TEXT in s:
        return "none"
    body = _norm(_MS.sub("", s)) or s
    # "X, Govt. Contractor" / "X, Class-I Contractor, <town>" describes a person's trade: those words prove no company
    body = _norm(_TRADE.sub(" ", body)) or body
    if _known(body) or _known(_PAREN.sub(" ", body)):
        return "company"
    if _NONE.match(body) or not re.search(r"[A-Za-zÀ-ÿ]{2}", body):
        return "none"
    if _HONORIFIC.search(body):
        return "individual"  # "X Const, Mr. J. K. T." / "Sh. A. Gupta" / "Shri. N. R., M/s. V Infra Ltd.": a person is named
    jv = bool(_JV.search(body))
    parts = [p for p in (_norm(x) for x in (_JV_SPLIT if jv else _PARTY_SPLIT).split(body)) if p]
    if _COMPANY.search(body):
        if len(parts) > 1 and any(_person_like(p) for p in parts):
            return "individual"  # a joint venture / pairing one of whose parties reads as a person
        if len(parts) <= 1 and _SOFT_HONORIFIC.match(body) and not _STRONG_RE.search(body) and _person_like(
                re.sub(r"(?i)[\s,]*(?:govt\.?|class\s*\w+|civil)?\s*contractors?\b.*$", "", body)) and re.search(
                r"(?i)\bcontractors?\b", body):
            return "individual"  # "Shri X, Contractor"
        if not _STRONG_RE.search(body) and _paren_person(body):
            return "individual"
        return "company"
    if _acronym(body):
        return "company"
    if len(parts) > 1 and all(_known(p) or _acronym(p) for p in parts):
        return "company"  # "L&T - Alstom", "DBL, MCL & DP Jain": only when every party is a known firm
    return "individual"


def is_company(name) -> bool:
    return classify(name) == "company"


def possible_individual(name) -> bool:
    return classify(name) == "individual"


def _keep(name) -> str:
    """The name as stored / shown: spaces tidied, nothing else changed (so a stored value never churns)."""
    return re.sub(r"\s+", " ", str(name or "").replace("\xa0", " ")).strip(" ,;")


def public(name) -> tuple[str | None, bool]:
    """(the name to show or None, withheld?). A stored `MARKER` (or the reader's phrase) counts as withheld."""
    s = _keep(name)
    if MARKER in s or PUBLIC_TEXT in s:  # also "[name withheld] - X Infra Ltd (JV)": one partner is withheld
        return None, True
    c = classify(s)
    if c == "company":
        return s, False
    return None, c == "individual"


def stored(name) -> str | None:
    """The value an ingest keeps: the company's name, `MARKER` for a possible individual, None for no contractor."""
    s = _keep(name)
    if MARKER in s or PUBLIC_TEXT in s:
        return MARKER
    c = classify(s)
    return s if c == "company" else MARKER if c == "individual" else None


# ---------------------------------------------------------------------------------------------------------------------
# A firm named after a person (builder pages, builders_export.py)
#
# `classify` shows "Ram Kripal Singh Construction Pvt Ltd" or "Satish Aggarwal & Co" as companies: they carry a company
# word, and on a project page they are the contract's party as the list prints it. A page ABOUT such a firm, adding up
# its contracts across the country, would be a page about a person's business, so the builder pages hold these back:
# no page, no name, counted only. `reads_as_person` is that rule.
# given names and surnames, beyond _PERSON_TOKENS, common enough that a firm name made of them reads as a person's
_NAMES_MORE = frozenset("""
aditya akash akhil alok aman amar amarjeet amrit anand anant anil anup anurag arjun arun arvind ashish ashwani atul
avinash babu bablu bal balbir baldev balraj balwant basant bharat bhagwan bhanu bhupendra bijay bimal binod birendra
brij brijesh chander chhotelal deepak deo devendra dhanraj dharam dharmendra dhruv dilip dinanath durgesh ganesh gautam
girish gopal gopi govind gulab gurdeep gurmeet gurpreet hanuman harbans hari harish harpal harpreet hemant inder
inderjit ishwar jagan jagat jagdeep jai jaipal jaswant jawahar jeevan jitender joginder jugal kailash kamal kamlesh
kanhaiya kanwar karan kartar kewal khem kishan kripal krishan kuldeep kulwant kunal lakhan lakhwinder laxman lokesh
madan madhav madhu mahabir mahavir mahinder makhan malkiat manish manoj mohinder mool mukund munna murari murli nand
nanak narayan narinder naveen navin nawal neeraj niranjan nitin om pankaj paramjit parmod pawan pradeep pramod pran
prem prithvi puran pushpendra raghav raghubir raghunath rahul rajan rajeev rajender rajinder rajiv rajkumar rajpal
rakesh ram raman ramji ramkumar ranbir randhir ranjit rattan ravi rohan rohit roop sachin sadhu sahab sajjan sandeep
sanjeev santosh satbir satish satpal satya shailendra shankar sharad shashi sher shiv shyam sita sohan sompal subhash
sudesh sudhir sukhdev sukhwinder sumer sunder surender surinder surya sushil swaroop tara tarun tej tilak trilok uday
umesh upendra ved vikram vinay vipin virender vishal vishnu vivek yash yogesh yogendra
aggarwal agrawal agarwal ahuja anand arya bajaj bakshi bhalla bhandari bhardwaj bhargava bhati bisht chadha chaudhari
chawla chopra choudhury dalal dhillon dixit dubey duggal gandhi gill goel grewal handa jaiswal jha kakkar kalra kanwar
kashyap kaushik khurana kohli lamba luthra madaan maheshwari malik mann mehra mishra nagpal nanda narang oberoi pandit
pathak rana rastogi rathore rawat sachdeva sahni sandhu sangwan sarin sehgal shukla sidhu singla sodhi sood suri tandon
thakkar tiwary trivedi tyagi upadhyay vaid vohra wadhwa walia yadav sahu mehta shah patel desai parikh modi bhatt
rao reddy naidu chowdary choudary raju varma iyengar menon nair pillai kurup thomas mathew george joseph varghese
das dey sarkar mukherjee banerjee chatterjee bhattacharya ganguly majumdar biswas mondal mandal saha pal kar
velji bhimji ratna sorathia lalji premji devji jivraj karsan naran naranbhai jethabhai ratilal kantilal shantilal
hasmukh mansukh dhirajlal manilal chhotalal mohanlal jamnadas bhagwandas shivhare singla bansal jindal mittal
goenka khaitan poddar dalmia birla ruia somani maheshwari kothari bhandari lodha surana chordia nahata dugar
""".split())
_NAMEISH = _PERSON_TOKENS | _NAMES_MORE
# words that are part of a firm's own name, not of a person's ("Vijay Nirman Company", "Prakash Asphaltings")
_FIRM_WORDS = re.compile(r"^(?:nirman|nirmaan|nirmiti|udyog|vikas|sangh|asphalt\w*|road|roads|national|new|modern|royal|"
                         r"supreme|star|global|united|eastern|western|northern|southern|central|hindustan|bharat|indian|"
                         r"maa|jai|shri|sri|shree|sree|om|sai|sons?)$", re.I)


_FIRM_STEM = re.compile(r"build|nfra|tech|con|struct|eng|proj|dev|corp|facilit|manag|servic|solution|system|trad|"
                        r"industr|enterpr|mill|power|energ|elect|steel|cement|stone|agro|bank|lift|elev|traffic|toll|"
                        r"motor|auto|logist|transp|ventur|estate|realt|land|earth|mineral|chem|pharm|food|cotton", re.I)
_MS_ANY = re.compile(r"(?<![A-Za-z])(?:m\s*\.?\s*/\s*s|messrs)(?![A-Za-z])[\s.,:-]*", re.I)


def _party_reads_as_person(part: str) -> bool:
    """One party of a firm name: the words before its first company word make a person's name ("Ram Kripal Singh",
    "K.G. Gupta", "J Kumar", "Satish Aggarwal"). One word alone ("Dilip", "Gawar") or initials alone ("H.G.", "G R") do
    not identify a person; all-capitals abbreviations ("MKC", "KNR") and words of a firm's own trade ("Buildwell",
    "Cotton Mills") are dropped first."""
    p = _norm(_SOFT_HONORIFIC.sub("", _norm(_MS_ANY.sub(" ", _PAREN.sub(" ", part)))))
    m = _COMPANY.search(p)
    lead = re.sub(r"(?<![A-Za-z])[PI]\.?\s*$", "", p[:m.start()] if m else p)  # "X Energy P. Ltd", "X (I) Pvt"
    toks = re.findall(r"[^\W\d_]+", lead)
    # initials written together before a surname: "DP Jain", "AK Shivhare", "PD AGRAWAL" (two or three capitals)
    if any(len(a) in (2, 3) and a.isupper() and a.lower() not in _NAMEISH and b.lower() in _NAMEISH
           for a, b in zip(toks, toks[1:])):
        return True
    toks = [x for x in toks if not (len(x) >= 2 and x.isupper() and x.lower() not in _NAMEISH)]  # MKC, KNR, SRSC
    initials = [x for x in toks if len(x) == 1]
    words = [x.lower() for x in toks if len(x) > 1 and x.lower() not in ("and", "of", "the")]
    words = [w for w in words if w in _NAMEISH or not _FIRM_STEM.search(w)]
    if not words or any(_FIRM_WORDS.match(w) and w not in _NAMEISH for w in words):
        return False
    if initials and len(words) == 1 and len(words[0]) >= 3:
        return True  # "K.G. Gupta", "S.P. Singla", "J Kumar", "B C Sahu"
    return len(words) >= 2 and any(w in _NAMEISH for w in words)


def reads_as_person(name) -> bool:
    """True when a firm name reads as a person's name (a proprietor's or a family's: "Ram Kumar Construction",
    "Satish Aggarwal & Co", "K.G. Gupta Infrastructure Pvt Ltd"), or classify() already calls it a possible
    individual. Every party of a joint venture is checked. Builder pages use it; nothing else does."""
    s = _norm(name)
    if not s or MARKER in s or PUBLIC_TEXT in s:
        return False
    if classify(s) == "individual":
        return True
    body = _norm(_MS_ANY.sub(" ", s))
    if _HONORIFIC.search(body):
        return True
    jv = bool(_JV.search(body))
    parts = [p for p in (_norm(x) for x in (_JV_SPLIT if jv else _PARTY_SPLIT).split(_JV.sub(" ", body))) if p]
    return any(_party_reads_as_person(p) for p in parts or [body])


# A person named in brackets inside a company's name ("SRM (Shri Ram Mehta) Contractors Pvt Ltd", "Amrutha
# Constructions Pvt Ltd (Venkateswara Rao)"): the company is shown, the bracket is dropped everywhere it is exported.
_BRACKET = re.compile(r"\s*[(\[]([^()\[\]]*)[)\]]")


def paren_people(name) -> list[str]:
    """The bracketed parts of a name that name a person (the brackets included), in order."""
    out = []
    for m in _BRACKET.finditer(str(name or "")):
        c = _norm(_MS.sub("", m.group(1)))
        if not c or _PAREN_OK.match(c) or _firm(c) or not re.search(r"[A-Za-z]{3}", c):
            continue
        if _SOFT_HONORIFIC.match(c) or _HONORIFIC.search(c) or _person_like(c) or _party_reads_as_person(c):
            out.append(m.group(0).strip())
    return out


def drop_paren_people(name) -> str:
    """The name without a person named in brackets: 'SRM (Shri Ram Mehta) Contractors Pvt Ltd' -> 'SRM Contractors
    Pvt Ltd'. Anything else is left as written."""
    s = str(name or "")
    for p in paren_people(s):
        s = s.replace(p, " ")
    return re.sub(r"\s+", " ", s).strip() if s != str(name or "") else s


# words that are not names: a "contractor" cell that is really a remark ("Under progress", "Tender called") or a
# firm known by an everyday word ("Feedback", "CE Testing") is withheld as a field but never searched for elsewhere
_PLAIN_WORDS = frozenset("""
under progress testing consulting consultant consultants tender tenders work works job jobs house in yet to be not
appointed awarded decided split splitted stretches stretch parts part state road roads new old the and of for with at
by from feedback international national india indian general green active plantation lucky traders stock joint
other others applicable balance terminated risk cost epc contractor contractors agency department division office
project projects section package phase highway highways bridge bypass survey design supervision quality control
""".split())


def sweep_key(name) -> str | None:
    """A withheld name as searched for in other text (quotes, raw rows): the name without 'M/s' and a leading
    Shri / Sri, only when it is distinctive enough to replace safely: two or more words none of which is an
    everyday word, initials with a name ("B. Murugan"), or one long word (9+ letters). None otherwise: a short single name ("Dayaram") or a remark
    ("Under progress") is withheld where it stands as a field, and never searched for in running text."""
    s = _norm(_MS.sub("", _norm(name)))
    if MARKER in s:
        return None
    s = _norm(_TRADE.split(s, maxsplit=1)[0]) or s  # "R. K. M. Govt. Contractor, <town>": the name before the trade
    s = _norm(_SOFT_HONORIFIC.sub("", s)) if len(s) > 12 else s
    s = _norm(re.sub(r"^(?:mr|mrs|smt|thiru|tmt|sh|dr|lt|er)\b\.?\s*(?=[A-Z])", "", s, flags=re.I)) or s
    toks = _tokens(s)
    words = [t for t in toks if len(t) > 1]
    if any(t in _PLAIN_WORDS for t in toks):
        return None
    if len(words) >= 2 and sum(len(t) for t in toks) >= 7:
        return s
    if len(words) == 1 and len(toks) >= 2 and len(words[0]) >= 5:
        return s  # initials and a name: "B. Murugan", "A.Kamaraj"
    if len(words) == 1 and len(words[0]) >= 9 and len(toks) == 1:
        return s
    return None


def sweep_regex(names) -> re.Pattern | None:
    """One pattern that finds any of the withheld names (longest first, case-insensitive, flexible spacing)."""
    keys = sorted({k for k in (sweep_key(n) for n in names) if k}, key=lambda k: (-len(k), k))
    if not keys:
        return None
    alts = [re.sub(r"\\ ", r"\\s+", re.escape(k)) for k in keys]
    return re.compile(r"(?<![A-Za-z])(?:(?:m\s*/\s*s|m/s|shri|sri|mr|sh|thiru)\.?\s*)?(?:" + "|".join(alts) + r")(?![A-Za-z])", re.I)


_FIRM_TAIL = re.compile(r"\s*(?:&|and)\s*(?:sons?|co|company|bros|brothers|ass\w+ates?)(?![A-Za-z])", re.I)


def sweep_sub(sweep: re.Pattern, s: str, text: str = PUBLIC_TEXT) -> str:
    """`s` with every withheld name replaced by `text`. A match that only opens a company's own name
    ("Dinesh Chandra R. Agrawal Infracon Pvt. Ltd.", the firm's words following directly) is left: that is the
    company, not the person. A partner of a joint venture ("X - Y Infra Pvt Ltd (JV)") is not a company's opening."""
    def rep(m):
        rest = re.sub(r"^\s*\((?:india|i|p|pvt)\)", " ", s[m.end():m.end() + 48], flags=re.I)  # "X (India) Pvt Ltd"
        tail = re.split(r"[|;\n(,/&]|\s[-–—]\s|–|—|\.-", rest, maxsplit=1)[0]
        if re.match(r"\s*[A-Za-z]", tail) and _COMPANY.search(tail):
            return m.group(0)
        if _FIRM_TAIL.match(s[m.end():m.end() + 24]):
            return m.group(0)  # "X & Sons", "X and Co.": the firm's own name
        return text
    return sweep.sub(rep, s)


def _exact(name: str) -> re.Pattern | None:
    """The name exactly as a list printed it (any spacing / line breaks between its words), for the row's own quote
    and the list's text. Too short to be safe -> None."""
    words = re.findall(r"[A-Za-z0-9]+|[^\sA-Za-z0-9]", _MS.sub("", name or "").strip(" ,;.-"))
    letters = sum(len(w) for w in words if w[0].isalnum())
    if letters < 5 or sum(1 for w in words if w[0].isalpha()) < 2:
        return None
    return re.compile(r"(?<![A-Za-z])(?:m\s*/\s*s\.?\s*)?" + r"\s*".join(re.escape(w) for w in words) + r"(?![A-Za-z])", re.I)


def clean_list(rows: list[dict], text: str | None = None, *, key: str = "contractor",
               text_keys=("quote", "project", "stage", "name", "note"), withheld=MARKER, flag: str | None = None,
               protect_key: str | None = "project") -> tuple[list[dict], str | None, int]:
    """The ingest rule for one parsed list (award list, status register, completed list): called before anything is
    stored, so a possible individual's name never reaches the DB or the list's cleaned text.

      rows[key]        a possible individual -> `withheld` (the constant marker, or None for sources that keep a
                       NULL + `flag`), `flag` set True
      rows[text_keys]  the same names removed from every row's quote / description (a name printed exactly as in
                       its contractor cell, and the distinctive ones wherever they appear)
      text             the list's own text, cleaned the same way, so "the quote is in the document" still holds

    `protect_key`: rows' field whose words are never treated as a name (a road "Damoh - Jabalpur" printed in a
    contractor cell). Rows are changed in place. -> (rows, text, how many names were withheld)."""
    held: list[str] = []
    own: list[tuple[dict, str]] = []
    for r in rows:
        v = r.get(key)
        if isinstance(v, str) and MARKER not in v and classify(v) == "individual":
            held.append(v)
            own.append((r, v))
            r[key] = withheld
            if flag:
                r[flag] = True
        elif isinstance(v, str) and MARKER in v and withheld != MARKER:
            r[key] = withheld  # a re-read cleaned copy: already withheld
            if flag:
                r[flag] = True
    if not held:
        return rows, text, 0
    protect = "\n".join(str(r.get(protect_key) or "") for r in rows if protect_key and r.get(key) is not None
                        and r.get("parse_quality", "full") == "full")
    exact = [x for x in (_exact(n) for n in sorted(set(held), key=lambda n: (-len(n), n))) if x is not None]
    rx = sweep_regex(sweep_keys(held, protect))

    def fix(v):
        if not isinstance(v, str) or not v:
            return v
        for ex in exact:
            v = ex.sub(lambda m: m.group(0) if _opens_company(v, m.end()) else MARKER, v)
        return sweep_sub(rx, v, MARKER) if rx is not None else v

    # 1. the row's own quote: its contractor cell IS the name (the parser set the cell's limits), so the name goes
    #    whatever follows it on the line (a state, a stage or an office name must not save it), short names too
    own_lines: set[str] = set()
    pats: list[re.Pattern] = []
    wrapped: list[tuple[str, str]] = []
    for r, v in own:
        pat = _exact(v) or _one_word(v)
        q = r.get("quote")
        if pat is None or not isinstance(q, str):
            continue
        ms = list(pat.finditer(q))
        if not ms:  # the cell's first word printed glued to the column before it ("4LRamesh Kumar")
            pat = re.compile(pat.pattern.replace("(?<![A-Za-z])", "", 1), re.I)
            ms = list(pat.finditer(q))
        pats.append(pat)
        if ms:
            m = ms[-1]  # the contractor comes after the project's name in a row
            keep_break = "\n" if "\n" in m.group(0) else ""
            r["quote"] = q[:m.start()] + MARKER + keep_break + q[m.end():]
            if keep_break:  # a name wrapped over two lines: those two lines, as a pair, are swapped in the text
                a0 = q.rfind("\n", 0, m.start()) + 1
                e0 = q.find("\n", m.end())
                e0 = len(q) if e0 < 0 else e0
                wrapped.append((q[a0:e0], q[a0:m.start()] + MARKER + keep_break + q[m.end():e0]))
        own_lines |= {" ".join(ln.split()) for ln in (r.get("quote") or "").split("\n") if MARKER in ln}
    # 2. the list's text: the same line of the same row (the line with the name replaced is one of the cleaned
    #    quote lines), so the quote is still found in the document
    if isinstance(text, str) and own_lines and pats:
        for old, new in wrapped:
            text = text.replace(old, new)
        lines = text.split("\n")
        for i, ln in enumerate(lines):
            for pat in pats:
                for m in pat.finditer(ln):
                    cand = ln[:m.start()] + MARKER + ln[m.end():]
                    c = " ".join(cand.split())
                    # the same line, or the line with the row's serial number printed in front of it
                    if c in own_lines or any(len(o) >= 20 and c.endswith(" " + o) for o in own_lines):
                        lines[i] = ln = cand
                        break
        text = "\n".join(lines)
    # 3. everywhere else: the distinctive names, unless the words open a company's own name
    for r in rows:
        for k in text_keys:
            if isinstance(r.get(k), str):
                r[k] = fix(r[k])
    return rows, fix(text), len(set(held))


def _one_word(name: str) -> re.Pattern | None:
    """A one-word name (too plain to search a whole document for): matched only inside its own row."""
    w = re.findall(r"[A-Za-z]+", _MS.sub("", name or ""))
    if len(w) != 1 or len(w[0]) < 4:
        return None
    return re.compile(r"(?<![A-Za-z])(?:m\s*/\s*s\.?\s*)?" + re.escape(w[0]) + r"(?![A-Za-z])", re.I)


def _opens_company(s: str, end: int) -> bool:
    """The text right after a name continues into a company's own name ("Dinesh Chandra R. Agrawal Infracon Pvt.
    Ltd."): that is the company, not the person."""
    rest = re.sub(r"^\s*\((?:india|i|p|pvt)\)", " ", s[end:end + 48], flags=re.I)
    tail = re.split(r"[|;\n(,/&]|\s[-–—]\s|–|—|\.-", rest, maxsplit=1)[0]
    return bool(re.match(r"[ \t]*[A-Za-z]", tail) and _COMPANY.search(tail)) or bool(_FIRM_TAIL.match(s[end:end + 24]))


# fields that hold a contractor / builder name wherever they appear in the citizen export
CONTRACTOR_KEYS = frozenset({"contractor", "contractor_was", "contractor_name", "concessionaire", "awardee",
                             "winner", "l1_bidder", "lowest_bidder", "bidder"})


TITLE_KEYS = frozenset({"title", "name", "quote", "text"})  # where a tender title is carried


def sanitize_tree(obj, sweep: re.Pattern | None = None, *, text: str = PUBLIC_TEXT, stats: dict | None = None,
                  skip_keys: frozenset = frozenset(), tender_titles: bool = False):
    """A copy of an export object with (1) every contractor-like field holding a possible individual's name
    replaced by `text` (and `<key>_withheld: true` set beside it), and (2) every known withheld name removed from
    every other string. `stats` counts {"fields": n, "strings": n}.

    A tender title keeps the short marker "[name withheld]" where a private person was named in it (title_mask:
    "from the house of [name withheld] to ..."): in a tender-like object (it has `tender_id`, or is a record made
    from a tender, or a change-feed entry of type tender), and everywhere when `tender_titles` (the tenders/
    files), the marker in `title` / `name` / `quote` / `text` is left as it is."""
    st = stats if stats is not None else {}
    # a person named in brackets inside a company's name: dropped from that field and wherever the same text appears
    brackets: set[str] = set()

    def collect(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k in CONTRACTOR_KEYS and isinstance(v, str):
                    brackets.update(paren_people(v))
                else:
                    collect(v)
        elif isinstance(o, list):
            for x in o:
                collect(x)

    collect(obj)

    def fix_text(v: str, keep_marker: bool = False) -> str:
        if brackets and ("(" in v or "[" in v):
            for b in brackets:
                if b in v:
                    v = re.sub(r"\s+", " ", v.replace(b, " ")).strip()
                    st["strings"] = st.get("strings", 0) + 1
        if MARKER in v and not keep_marker:
            v = v.replace(MARKER, text)
            st["strings"] = st.get("strings", 0) + 1
        if sweep is not None and sweep.search(v):
            new = sweep_sub(sweep, v, text)
            if new != v:
                st["strings"] = st.get("strings", 0) + 1
                v = new
        return v

    def walk(o, key=None, tender=False):
        if isinstance(o, dict):
            out = {}
            tender = tender_titles or "tender_id" in o or o.get("from_tender") is True or o.get("type") == "tender" \
                or (tender and key in ("params", "status", "plain", "title_plain"))
            for k, v in o.items():
                # a tender's readable title per language (contract 2.34) keeps the marker like its official title
                if tender and (k in TITLE_KEYS or key == "title_plain") and isinstance(v, str):
                    out[k] = fix_text(v, keep_marker=True)
                    continue
                if k in CONTRACTOR_KEYS and isinstance(v, str) and k not in skip_keys:
                    c = classify(v)
                    if c == "individual" or MARKER in v or PUBLIC_TEXT in v:
                        st["fields"] = st.get("fields", 0) + 1
                        out[k] = text
                        out[f"{k}_withheld"] = True
                        continue
                    if c == "none" and k == "contractor":
                        out[k] = None
                        continue
                    if c == "company" and paren_people(v):
                        st["fields"] = st.get("fields", 0) + 1
                        out[k] = fix_text(drop_paren_people(v))
                        continue
                out[k] = walk(v, k, tender)
            return out
        if isinstance(o, list):
            return [walk(x, key, tender) for x in o]
        if isinstance(o, str):
            return fix_text(o)
        return o

    return walk(obj)


# ---------------------------------------------------------------------------
# the names the store holds (before `tracker redact-names`; afterwards: none)
# ---------------------------------------------------------------------------

# (table, column) pairs whose value is a contractor name as an agency's list printed it
CONTRACTOR_COLUMNS = (("registry_projects", "contractor"), ("award_rows", "contractor"), ("award_items", "contractor"),
                      ("nhidcl_rows", "contractor"), ("nhai_completed_rows", "contractor"), ("tmrg_facts", "contractor"))
# PMIS layers (MoRTH / NHIDCL records): the contractor, the DPR consultant and the supervising engineer's firm
PMIS_NAME_FIELDS = ("concession", "dpr_consul", "ae_ie_cmpn")
FACT_TABLES = ("sh_facts", "sx_facts")  # field 'contractor', value a JSON string
# sources whose contractor field is a phrase cut from running text (a blog's sentence): withheld field by field,
# but never searched for in other text (a wrong cut like "June" or "Continental" would blank real words)
LOOSE_TABLES = ("tmrg_facts",)


def _json_str(v):
    import json
    try:
        j = json.loads(v)
    except (TypeError, ValueError):
        return v
    return j if isinstance(j, str) else None


def stored_names(conn) -> dict[str, set[str]]:
    """{'structured': names from lists and registers, 'loose': names cut from running text}: every stored
    contractor value that `classify` calls a possible individual. `conn`: a DB-API (sqlite3) connection."""
    out = {"structured": set(), "loose": set()}
    have = {r[0] for r in conn.execute("select name from sqlite_master where type='table'")}
    for t, col in CONTRACTOR_COLUMNS:
        if t in have:
            kind = "loose" if t in LOOSE_TABLES else "structured"
            out[kind] |= {r[0] for r in conn.execute(f"select distinct {col} from {t} where {col} is not null")
                          if classify(r[0]) == "individual"}
    for t in FACT_TABLES:
        if t in have:
            for (v,) in conn.execute(f"select distinct value from {t} where field = 'contractor'"):
                v = _json_str(v)
                if isinstance(v, str) and classify(v) == "individual":
                    out["structured"].add(v)
    if "registry_projects" in have:
        import json
        for (a, cons) in conn.execute("select attrs, consultants from registry_projects where agency <> 'NHAI'"):
            vals = [(json.loads(a) if a else {}).get(k) for k in PMIS_NAME_FIELDS] if a else []
            vals += list((json.loads(cons) if cons else {}).values()) if cons and cons.startswith("{") else []
            for v in vals:
                if isinstance(v, str) and classify(v) == "individual":
                    out["structured"].add(v)
    return out


def sweep_keys(names, protect: str = "") -> list[str]:
    """The withheld names worth searching for in other text: distinctive ones (`sweep_key`), minus any that also
    occur in `protect` (all project names joined: 'Damoh - Jabalpur' in a contractor cell is a road, not a person)."""
    low = protect.lower()
    keys = {k for k in (sweep_key(n) for n in names) if k}
    return sorted(k for k in keys if k.lower() not in low)


def gate_files(files: dict, withheld=(), protect: str = "", *, sweep_skip=("tenders/",)) -> dict:
    """The citizen export's last gate, over {relative path: object | bytes}: every JSON object goes through
    `sanitize_tree` (in place in `files`). Known withheld names are searched for only in files that contain one
    (a cheap text test first), and not under `sweep_skip` (tender lists: a title's "road to the house of ..." is
    another person who happens to share a name; the fields there are still checked). Returns the counts."""
    import json
    keys = sweep_keys(withheld, protect)
    low_keys = [k.lower() for k in keys]
    stats = {"fields": 0, "strings": 0, "files": 0, "names_known": len(keys)}
    for rel, obj in list(files.items()):
        if isinstance(obj, (bytes, bytearray)):
            continue
        sweep = None
        if low_keys and not rel.startswith(tuple(sweep_skip)):
            text = json.dumps(obj, ensure_ascii=False, default=str).lower()
            hit = [k for k, lk in zip(keys, low_keys) if lk in text]
            sweep = sweep_regex(hit) if hit else None
        before = (stats["fields"], stats["strings"], stats.get("titles", 0))
        files[rel] = sanitize_tree(obj, sweep, stats=stats, tender_titles=rel.startswith("tenders/"))
        # tender titles: a private person named in a location phrase is withheld (title_mask; the store is masked
        # at ingest, this is the last gate). Every title under tenders/, and every tender-like object elsewhere
        from .title_mask import mask_export
        files[rel] = mask_export(files[rel], every_title=rel.startswith("tenders/"), stats=stats)
        if (stats["fields"], stats["strings"], stats.get("titles", 0)) != before:
            stats["files"] += 1
    return stats


# ------------------------------------------------------------------------------------------------ people in prose
# A person named with a title in running text ("Prime Minister Shri X Y", "Union Minister ... Shri X", "Member of
# Parliament, Shri X"): the LLM cache keeps no such name (llm.LLM.call), and the quote checks of its users compare
# against the document text with the same names removed (`redact_people` on both sides), so a cached quote still
# verifies. A titled run that names a place, a building or a deity ("Shri Mata Vaishno Devi Katra", "Dr. Ambedkar
# Nagar", "Dr. Syama Prasad Mookerjee Tunnel", "Shri Chhatrapati Shivaji Maharaj Terminus") is not a person and stays.
PERSON_REMOVED = "[name removed]"  # the Parliament scrub's marker too (sources/rail_sansad.py `_REMOVED`)
_PERSON_TITLE = r"(?:Shrimati|Shri|Smt|Sushri|Kumari|Dr|Prof|Mrs|Mr|Ms|SHRIMATI|SHRI|SMT|SUSHRI|KUMARI|DR|PROF|MRS|MR)"
_PERSON_RUN = re.compile(rf"(?<![A-Za-z]){_PERSON_TITLE}\b\.?[ \t]+"
                         r"(?P<run>(?:[A-Z]\.|[A-Z][A-Za-z'’\-]*\.?)(?:(?:[ \t]+|(?<=\.))(?:[A-Z]\.|[A-Z][A-Za-z'’\-]*\.?)){0,5})")
_PLACE_WORDS = frozenset("""
nagar nagari puram terminus terminal station junction jn halt marg mahamarg path road setu bridge tunnel port airport
expressway highway chowk square circle hospital college university institute stadium bhawan bhavan sadan mandir temple
sahib gurudwara katra devi mata dham park line metro corridor district colony cantonment hall complex kshetra tirth
peeth ashram math ghat market bazar bazaar udyan vihar enclave kendra vidyalaya school trust board samiti yojana
pariyojana scheme award puraskar memorial smarak sarovar lake dam barrage canal nahar flyover underpass interchange
toll plaza tower ji's samruddhi international
""".split())
_DEITY_FIRST = frozenset("""
mata guru ram rama krishna hanuman ganesh ganesha jagannath venkateswara balaji sai amarnath kedarnath badrinath
vaishno kashi vishwanath mahakal mahakaleshwar somnath dwarkadhish shirdi tirupati durga kali shiv shiva ayodhya
bhagwan swaminarayan
""".split())
_HINDI_STOP = r"(?:ने|को|का|की|के|से|में|पर|द्वारा|जी|और|एवं|तथा|आज|ने,)(?![\u0900-\u097F])"
# (an honorific starts a word: "कन्याकुमारी" and "कॉरिडॉर" hold none)
_HINDI_PERSON = re.compile(r"(?<![\u0900-\u097F])(?:श्रीमती|सुश्री|कुमारी|डॉ\.?|श्री)[ \t]*"
                           rf"(?P<run>(?!{_HINDI_STOP})[\u0900-\u097F]+(?:[ \t]+(?!{_HINDI_STOP})[\u0900-\u097F]+)?)")
_HINDI_PLACE = ("नगर", "देवी", "माता", "धाम", "स्टेशन", "मंदिर", "मार्ग", "सेतु", "हवाई", "अड्डा", "साहिब", "राम", "कृष्ण",
                "गुरु", "हनुमान", "गणेश", "जगन्नाथ", "महाकाल", "विश्वनाथ", "टर्मिनस", "विश्वविद्यालय", "अस्पताल")


def _people_sub(m: re.Match, text: str) -> str:
    toks = [t.strip(".").lower() for t in m.group("run").split()]
    after = [t.strip(".,;:()").lower() for t in text[m.end():m.end() + 40].split()[:3]]
    if toks and toks[0] in _DEITY_FIRST:
        return m.group(0)
    if any(t in _PLACE_WORDS for t in toks) or any(t in _PLACE_WORDS for t in after[:2]):
        return m.group(0)
    return PERSON_REMOVED


def redact_people(text):
    """`text` with every titled person's name replaced by `PERSON_REMOVED`; anything else unchanged. Idempotent."""
    if not isinstance(text, str) or not text:
        return text
    out = _PERSON_RUN.sub(lambda m: _people_sub(m, m.string), text)
    if any("ऀ" <= ch <= "ॿ" for ch in out):
        out = _HINDI_PERSON.sub(lambda m: m.group(0) if any(w in m.group("run") for w in _HINDI_PLACE) else PERSON_REMOVED, out)
    return out


def redact_people_tree(obj):
    """`redact_people` over every string of a JSON-like tree (an LLM response); keys are left alone."""
    if isinstance(obj, str):
        return redact_people(obj)
    if isinstance(obj, list):
        return [redact_people_tree(v) for v in obj]
    if isinstance(obj, dict):
        return {k: redact_people_tree(v) for k, v in obj.items()}
    return obj

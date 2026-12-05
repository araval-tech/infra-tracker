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

Since 2026-12-06 (readable titles, contract 2.34) also, all checked on the stored titles against public figures and
places named after people (three samples of 50; "Gandhi Marg", "Patel Nagar", "Prem Singh Ka Pura", "Nizam Chaudhary
Deeh", "Vivek Sharma Street", "Kishore Pathak Balika Vidyalaya" stay):

  bare + house          "passing by Gulab Patels house", "Road Ramsumer house", "Siyaram tubewell" (after a connecting
                        word, "by", "in", "road", "or": not after an office, "AEE Machhrouli Residence")
  Hindi possessions     "Ramdhani ke Ghota", "Hori lal ke Gonda" (ghota, gonda, goadha, gher, nohra ...)
  "X wali gali"         the lane where X lives ("Monu Joshi Wali Gali"); never "X wala road / marg"
  route ends            two or three words ending in a surname (or a name word after a name) right before or after
                        "to / se / from / tak": "From Vikky Jain to Narmada Bansal in ward no 01"; not when a place or
                        settlement word follows ("Garhi Rathore link road", "Jaiswal Dairy")
  listed neighbours     names in a list next to a withheld one ("se Shiv Prasad Pandey, Nand Kumar, [X] ke ghar")

Not withheld (06-Dec-2026, after a check of the readable titles): an office before the house word ("District
Development Officer's residence", "GM's bungalow", "Pradhan's house", "village head's house"), a state ("Jharkhand
Home Guard"), an institution after the name ("M.S. Chauhan Degree College"), a square or a community hall ("Jhula Chok
Yadav Dharmshala"), a village on the route ("passing through Ahirauli Tiwari"), a mohalla named after someone
("Mohalla Late Haji Shafi"); a name stops at a place or an ordinary word ("Mohalla Wajidpur South [X] house", "the
area beyond [X]'s orchard"), and nothing inside Devanagari is read (Hindi text is never cut).

The readable titles (tender_titles.withhold) are read with these rules too, and a name withheld in one form of a
title is withheld in all of them.

Known misses (kept narrow on purpose): a single given name ("to Guddu"), a surname the lists do not know ("Dharmaraj
Davande to Sukhdev Masodkar"), and words run together by the portal ("SEWARAMHOUSEAND", unless the readable title
separates them).
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

from .names import _NAMEISH, MARKER

# a run of Devanagari is one token and never a word: a name is read in Latin letters only, and nothing is cut out of
# a Hindi word ("सब Mr पर जलमार्ग" stays)
_TOKEN = re.compile(r"[A-Za-z][A-Za-z.']*|\d+|[\u0900-\u097F]+|[^\sA-Za-z\d]")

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
section division subdivision circle zone behind opposite opp during connected connecting joining adjoining
nikalkar jakar milakar area beyond across after before past end front back chok chouk choraha chaurasta tiraha
chouraha chourha chaurha tiraaha crossing moh south north east west dakshini uttari purvi paschimi dakshin purab
paschim lekar aaramill aramill aramil
""".split())

# a person described by office, not by name: never masked on its own, and cut from the front of a masked name
_ROLE = frozenset("""
pradhan sarpanch mukhiya mukhia tahsildar tehsildar lekhpal patwari numberdar lambardar nambardar chairman
councillor councilor parshad parshid sabhasad member mla mp minister mantri vidhayak sansad sdm dm bdo collector
commissioner president secretary adhyaksh adhyaksha pramukh upsarpanch up subedar subadar hawaldar havildar
purv bhutpurv ex former retired retd rtd master masterji teacher doctor vaid pujari pandit maulvi imam mahant
thekedar contractor dealer kotedar kotdar owner landlord zamindar jamindar kisan farmer
aee ae je jen xen ee se sdo sde sdm ce cmo ssp asp dsp si ase aen dfo rfo engineer officer inspector ranger
gm agm dgm cgm ceo cmd adm adc ddo cdo dig ig igp dgp principal headmaster warden manager director registrar
head headman incharge development executive assistant junior chief deputy additional superintending divisional
""".split())

# a group, an institution or a thing after "house of / land of": not a person
_NOT_PERSON = frozenset("""
school college vidyalaya vidyalay mandir temple masjid mosque church gurudwara gurdwara panchayat samiti society
department deptt dept office bank company ltd limited hospital trust board corporation nigam forest govt government
police thana station railway railways pwd nhai university sangh club committee bhawan bhavan kendra centre center
anganwadi community people villagers farmers public private sc st obc beneficiaries owners residents families
tribe tribes caste castes muslims hindus mahadalit dalit dalits harijan harijans adivasi island colony basti
mohalla tola village gram nagar ward sabha mandal parishad palika nigam authority mission scheme yojana
god lord representatives parliament commons assembly worship prayer dairy agency store stores
jharkhand bihar odisha orissa punjab haryana rajasthan gujarat maharashtra karnataka kerala tamil nadu telangana
andhra pradesh uttarakhand uttaranchal himachal assam meghalaya manipur mizoram nagaland tripura sikkim arunachal
goa chhattisgarh bengal jammu kashmir ladakh delhi chandigarh puducherry pondicherry india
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
dharmshala dharamshala dharmashala chok chouk chauraha chouraha choraha chaurasta tiraha crossing turn mod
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
_OF = re.compile(rf"(?i)(?<![A-Za-z])(?:(?:{_POSS_NOUN})\s+(?:of|off)|h\s?[/.]\s?o\.?|nho\s+of)(?![A-Za-z])\s*(?:the\s+)?")
_OF_GUARD = re.compile(r"(?i)(?:guest|rest|power|pump|ware|store|circuit|club|court|light|customs?|dak|inspection|"
                       r"staff|toll|green|boat|slaughter|meter|switch|control|generator|engine|play|sports|cricket|"
                       r"paddy|football|helipad|parade|oil|gas|coal|air|nursing|shelter|officers?|old\s+age|children|"
                       r"funeral|transit|quarantine|remand|observation|night)\s*$")
_HI_NOUN = (r"ghar|ghr|makan|makaan|khet|dukan|dukaan|bag|bagh|bagiya|bageecha|bagicha|kothi|plot|darwaje|darwaza|"
            r"darvaje|nalkoop|nalkup|tubewell|tubel|awas|aawas|niwas|nivas|house|shop|chakki|kuan|kua|kuaan|"
            r"boring|ahata|hata|bada|baithak|khalihan|jameen|zameen|jamin|tal|bore|field|trolley|chabutra|sahan|"
            r"ghota|gonda|goadha|godha|gher|nohra|nauhra|kothar|bhatte|bhatthe")
_KE = re.compile(rf"(?i)(?<![A-Za-z])(?:ke|ki|kee|kay|k|ka)\s+(?:{_HI_NOUN})(?![A-Za-z])")
_POSS = re.compile(rf"(?i)['’]\s?s\s+(?:{_POSS_NOUN})(?![A-Za-z])")
_HON_RE = re.compile(rf"(?<![A-Za-z])(?:{_HON})(?![A-Za-z])\s*")
_HON_BEFORE = re.compile(r"(?i)(?:\bpm|school|college|vidyalaya|vidyalay|hospital|mandir|temple|institute|university|"
                         r"trust|ashram|stadium|park|\bmohall?ah?|\bmuhall?a|\bmoh\.?|\bcolony|\bbasti|\btola|\bnagar|"
                         r"\bpurwa|\bmajra|\bdhani)\s*$")
# "from Abhinandan Singh house to Sushil Singh house": a bare name + house, only between connecting words
_BARE = re.compile(r"(?i)(?<![A-Za-z])(?:house|hous|hosue|houe|houst|home|ghar|makan|makaan|residence|tube\s?well|nalkoop|"
                   r"nalkup|bore\s?well)(?![A-Za-z])"
                   r"(?!\s*(?:building|bldg|no\b|number|complex|hold|tax|keeping|wise|type|guards?\b|\d))")
# the word before a bare "X house": a connecting word, or a road / place the house is on ("Road Ramsumer house")
_BARE_BEFORE = frozenset("""from to via and towards toward near upto up till se tak va v evam aur of by at in behind
opposite beside passing through road rd marg colony street gali lane or form frm nearby infront""".split())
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
govt government sarkari nagar nigam palika private
publishing fashion steak ale public private own his her their every pucca kutcha kaccha kachha pakka mud damaged
burnt each single double first second last same said above existing type quarter quarters cm pm dm sp dc sdm ro
""".split())
_KIN = frozenset("kin putra putri pita patni pati".split())  # "kin" stands for s/o, w/o, d/o (see `spans`)
_KIN_RE = re.compile(r"(?i)(?<![A-Za-z])[swd]/o(?![A-Za-z])")
_PLACE_END = re.compile(r"(?i)(?:pur|pura|puram|puri|nagar|garh|ganj|gunj|abad|kot|patnam|palli|pally|pet|peta|giri|"
                        r"sahib|dham|wara|wada|khera|kheda|gaon|city|rangam|sailam|kakulam|perumbudur)$")


# surnames the lists of residents in urban tender titles carry (besides names._NAMEISH): a run of words ending in one
# of these, between "from / to / se / tak", is a person ("Devendra Jain to Ramlakhan Bhadoria")
_SURNAMES = frozenset("""
bhadoria bhadouria bhadauria bhadauriya ahirwar kushwah kushwaha rajawat tripathi tiwari tiwary dwivedi chaturvedi
trivedi pandey pande mishra shukla dubey dube awasthi bajpai shrivastava srivastava shrivastav srivastav saxena rathore
rathour chauhan tomar sikarwar gurjar gujjar jatav lodhi kurmi kuril prajapati maurya kashyap nishad rajput verma varma
soni sahu jaiswal agrawal agarwal aggarwal goyal goel mittal singhal garg jindal khandelwal maheshwari ojha upadhyay
upadhyaya vishwakarma raikwar dohare khare kori kewat dhakad dangi meena jadon jadaun parihar baghel chandel bundela
yadav patel sharma gupta jain bansal shivhare rawat negi bisht chaudhary choudhary chaudhari katiyar sachan gangwar
rajak dixit dikshit bhargava kushwah sengar bhatnagar nigam purohit vyas joshi bhadouriya narwariya mehra chouhan
bhat dar lone mir wani malik ganie kunwar kanwar
""".split())
_NAME_END = re.compile(r"(?i)(?:lal|chand|ram|nath|endra|indra|kumar|prakash|shankar|deen|dayal|devi|bai|wati|vati|"
                       r"veer|vir|pal|das|dutt|raj|esh|ender|inder|preet|jeet|jit)$")
_PUBLIC_W = re.compile(rf"(?<![a-z])(?:{_PUBLIC.pattern})(?![a-z])", re.I)  # whole words ("n tr" is not NTR)
# "X wali gali" (the lane where X lives) and "X wale ghar"; never "X wala road / marg", a road's own name
_WALI = re.compile(r"(?i)(?<![A-Za-z])(?:(?:wali|vali)\s+(?:gali|galli|lane)|(?:wala|wale|vala|vale)\s+(?:ghar|makan|baithak|"
                   r"dukan|khet))(?![A-Za-z])")
# a settlement or plot named after its founder follows the name: "Nizam Chaudhary Deeh", "Bhagwan Das Chak"
_SETTLEMENT = frozenset("""deeh dih chak purwa purva tola nagla majra dera basti khera kheda gaon pura patti garhi garh
link sampark khas kalan khurd buzurg bujurg""".split())
_ROUTE = re.compile(r"(?i)(?<![A-Za-z])(?:to|se|from|tak|upto|till)(?![A-Za-z])")
# words between a name and the place word it names: "M.S. Chauhan Degree College", "Ram Singh Inter College"
_INST_QUAL = frozenset("""degree inter intermediate polytechnic convent public girls boys kanya balika primary junior
high higher secondary senior model govt government sarkari english medium""".split())
# a run of names right after these is a village or hamlet on the route ("passing through Ahirauli Tiwari to ...")
_PLACE_BEFORE = frozenset("through via village vill gram gaon mauza mouza majra".split())
_LINK_ROAD = re.compile(r"(?i)(?<![A-Za-z])(?:sampark|link|approach)\s+(?:marg|road|rd|sadak|sarak|path)(?![A-Za-z])")
_DIRECTION = frozenset("south north east west dakshini uttari purvi paschimi dakshin purab paschim".split())


def _placey(t: str) -> bool:
    """A word that names a place, not a person: a direction, or a town-like ending (Wajidpur, Ramnagar) that is no name."""
    w = _low(t)
    return w in _DIRECTION or (len(w) > 4 and _PLACE_END.search(w) is not None and w not in _NAMEISH
                               and w not in _SURNAMES)


@lru_cache(maxsize=1)
def _words() -> frozenset[str]:
    """Ordinary English words (tender_words.txt, the readable-title check's list), less the name words."""
    path = Path(__file__).with_name("tender_words.txt")
    try:
        ws = {w.strip() for w in path.read_text(encoding="utf-8").splitlines() if w.strip() and not w.startswith("#")}
    except OSError:
        ws = set()
    return frozenset(ws - _NAMEISH - _SURNAMES)


def _surname_run(tokens: list[str]) -> bool:
    """Words that read as a private person's name: two or three words, the last a known surname or name word, none
    a place, institution, role or connecting word, and not a public figure."""
    low = [_low(t) for t in tokens]
    if not 2 <= len(low) <= 3 or not all(t.isalpha() and len(t) >= 2 for t in low):
        return False
    if any(t in _STOP or t in _ROLE or t in _PLACE or t in _NOT_PERSON or t in _HOUSE_MOD or t in _SETTLEMENT
           or t in _words() for t in low):
        return False
    if all(t in _DEITY for t in low) or _PUBLIC_W.search(" ".join(low)) or any(_PLACE_END.search(t) for t in low):
        return False
    return low[-1] in _SURNAMES or (low[-1] in _NAMEISH and (low[0] in _NAMEISH or _NAME_END.search(low[0]) is not None))


def _route_names(s: str) -> list[tuple[int, int]]:
    """Private people named as the ends of a stretch with no house word: "From Vikky Jain to Narmada Bansal in ward
    no 01", "DEVENDRA JAIN TO RAMLAKHAN BHADORIA ...". The words before and after "to" / "se" / "tak" are read; a
    run followed by a place word is a place named after someone ("Patel Nagar", "Gandhi Marg") and stays."""
    out = []
    if _LINK_ROAD.search(s):
        return out  # "Kela Lal Khan se Maihar Kabirpur tak sampark marg": the ends of a link road are villages
    toks = [(m.group(0), m.start(), m.end()) for m in _TOKEN.finditer(s)]
    words = [i for i, t in enumerate(toks) if _is_word(t[0])]

    def place_after(j: int) -> bool:
        words_after = [toks[k][0] for k in range(j, len(toks)) if _is_word(toks[k][0])]
        while words_after and _low(words_after[0]) in ("ji", "jee", "sahab", "saheb"):  # "Ghanshyam Verma Ji Lane"
            words_after = words_after[1:]
        if len(words_after) >= 2 and _low(words_after[0]) in ("ka", "ki", "ke") and _low(words_after[1]) in _SETTLEMENT:
            return True  # "Prem Singh Ka Pura": a hamlet named after its founder
        while len(words_after) >= 2 and _low(words_after[0]) in _INST_QUAL and _low(words_after[0]) not in _PLACE:
            words_after = words_after[1:]  # "Chauhan Degree College"
        if len(words_after) >= 2 and _low(words_after[0]) not in _STOP and _low(words_after[1]) in _PLACE:
            return True  # "Pooja Sharma Arogya Mandir": an institution's name
        nxt = words_after[0] if words_after else ""
        return _low(nxt) in _PLACE or _low(nxt) in _NOT_PERSON or _low(nxt) in _HOUSE_MOD or \
            _low(nxt) in _SETTLEMENT or _low(nxt) in ("house", "ghar", "makan", "residence", "gali", "galli", "lane",
                                                      "dairy", "street")

    for m in _ROUTE.finditer(s):
        k = next((i for i, t in enumerate(toks) if t[1] == m.start()), None)
        if k is None:
            continue
        # the run before the connector: back to the previous stop word or non-word
        run, j = [], k - 1
        while j >= 0 and _is_word(toks[j][0]) and _low(toks[j][0]) not in _STOP and len(run) < 3:
            run.insert(0, j)
            j -= 1
        while len(run) > 2 and not _surname_run([toks[i][0] for i in run]):
            run = run[1:]  # "Agency Chandan Katiyar to": the name is the last two words
        if run and j >= 0 and j == run[0] - 1 and _low(toks[j][0]) in _PLACE_BEFORE:
            run = []  # "passing through Ahirauli Tiwari to Baragaon": a village
        if run and _surname_run([toks[i][0] for i in run]):
            out.append((toks[run[0]][1], toks[run[-1]][2]))
        # the run after it: up to the first surname ("RAMLAKHAN BHADORIA | VIRENDRA SHIVHARE GALI")
        run, j = [], k + 1
        while j < len(toks) and _is_word(toks[j][0]) and _low(toks[j][0]) not in _STOP and len(run) < 3:
            run.append(j)
            if _low(toks[j][0]) in _SURNAMES and len(run) >= 2:
                break
            j += 1
        if run and _surname_run([toks[i][0] for i in run]) and not place_after(run[-1] + 1):
            out.append((toks[run[0]][1], toks[run[-1]][2]))
    return out


def _namey(tokens: list[str]) -> bool:
    """Words with a name in them (a known name or surname, or a name ending: -lal, -chand, -endra ...)."""
    low = [_low(t) for t in tokens]
    if not low or any(t in _PLACE or t in _NOT_PERSON or t in _HOUSE_MOD or t in _SETTLEMENT for t in low):
        return False
    return any(t in _NAMEISH or t in _SURNAMES or (len(t) >= 5 and _NAME_END.search(t)) for t in low)


_LIST_SEP_BEFORE = re.compile(r"(?i)(?:,|\band|&|\bva|\bv|\baur|\bevam)\s*$")
_LIST_SEP_AFTER = re.compile(r"(?i)^\s*(?:,|and\b|&|va\b|v\b|aur\b|evam\b)\s*")


def _neighbours(s: str, found: list[tuple[int, int]]) -> list[tuple[int, int]]:
    """Names listed next to a withheld one ("se Shiv Prasad Pandey, Nand Kumar, [X] ke ghar"): each neighbour across a
    comma / and / va that reads as a name is withheld too."""
    out = []
    for a, b in list(found):
        pos = a
        for _ in range(4):  # backwards
            sep = _LIST_SEP_BEFORE.search(s[max(0, pos - 8):pos])
            if not sep:
                break
            end = pos - (len(s[max(0, pos - 8):pos]) - sep.start())
            prev = _backward(s, end, limit=3)
            if not prev or not _person(prev[2]) or not _namey(prev[2]):
                break
            out.append((prev[0], prev[1]))
            pos = prev[0]
        pos = b
        for _ in range(4):  # forwards
            sep = _LIST_SEP_AFTER.match(s[pos:pos + 8])
            if not sep:
                break
            nxt = _forward(s, pos + sep.end(), limit=3)
            if not nxt or not _person(nxt[2]) or not _namey(nxt[2]) or s.startswith(MARKER, pos + sep.end()):
                break
            out.append((nxt[0], nxt[1]))
            pos = nxt[1]
    return out


def _low(t: str) -> str:
    return re.sub(r"['’]s$", "", t.lower()).strip(".'’")  # "Pradhan's" is the office


def _is_word(t: str) -> bool:
    return t[:1].isascii() and t[:1].isalpha()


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
        if lw in _STOP or lw in _ROLE or lw in _SETTLEMENT or _placey(t) or (lw in _words() and lw not in _HON_TOKEN):
            hit_stop = True  # "Mohalla Wajidpur South Jagdish Srivastava house": the name starts after the place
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
    if any(t.endswith("s") and t[:-1] in _ROLE for t in low):  # "Pradhans house": the office, not a name
        return False
    if all(len(t) <= 1 for t in low):
        return False
    if all(t.isupper() and len(t) <= 5 for t in tokens) and not all(c.isupper() or not c.isalpha() for c in "".join(tokens)):
        return False
    return not all(t in _STOP or t in _ROLE for t in low)


def _role_gap(s: str, a: int, b: int) -> bool:
    """An office between a name and its house word ("District Development Officer's", "Raghav Ram Kotedar ke ghar")."""
    return any(_is_word(t) and _low(t) in _ROLE for t in _TOKEN.findall(s[a:b]))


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
    letters = [c for c in s.replace(MARKER, " ") if c.isalpha()]  # the marker's own letters do not count
    up = sum(c.isupper() for c in letters) / max(1, len(letters))
    mixed = 0.15 < up < 0.85  # in an ALL CAPS (or all lower case) title an all-capitals word is not an acronym

    def acronym(tokens: list[str]) -> bool:  # "land of NHAI", "nursing home of GMCH Jammu" in a mixed-case title
        return mixed and tokens[0].isupper() and len(tokens[0].strip(".")) >= 3

    for m in _OF.finditer(s):
        if _OF_GUARD.search(s[max(0, m.start() - 14):m.start()]) or s.startswith(MARKER, m.end()):
            continue
        f = _forward(s, m.end())
        # "land of NHAI", "field of PWD Division": an acronym after land / field / plot is a body; after house /
        # residence / shop it is a person's initials ("house of CSP Chaudhary")
        body = bool(re.match(r"(?i)land|fields?|plots?|farm", m.group(0).strip())) and f and acronym(f[2])
        dotted = "." in m.group(0) and m.group(0).strip()[:1].lower() == "h"  # "H.O": also "Head Office"
        if dotted and not (f and _namey(f[2])):
            continue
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
            if b and _person(b[2]) and not acronym(b[2]) and not (_role_gap(s, b[1], m.start()) and not _namey(b[2])):
                out.append((b[0], b[1]))
    for m in _BARE.finditer(s):
        if any(a <= m.start() <= b + 1 for a, b in out):
            continue
        b = _backward(s, m.start(), limit=3)
        if not b or not _person(b[2]) or acronym(b[2]):
            continue
        low = [_low(t) for t in b[2]]
        before = _TOKEN.findall(s[max(0, b[0] - 12):b[0]])
        if any(t in _HOUSE_MOD for t in low) or (len(low) == 1 and low[0] in _DEITY) or max(len(t) for t in low) < 4:
            continue  # ("Hari Shankar house" is a person: two deity words are a name)
        if _role_gap(s, b[1], m.start()) and not _namey(b[2]):
            continue  # "District Development Officer's residence": an office
        if not before or _low(before[-1]) not in _BARE_BEFORE and _low(before[-1]) not in _SETTLEMENT \
                and before[-1] not in (",", "&") and not before[-1].isdigit():
            continue  # only "from / to / via / and X house" or after a house number: else a building's own name
        if _low(before[-1]) in _ROLE:
            continue  # "AEE Machhrouli Residence": an office's residence at a place
        out.append((b[0], b[1]))
    for m in _WALI.finditer(s):  # "SHRIKRISHAN TRIPATHI WALI GALI": the lane of a resident
        b = _backward(s, m.start(), limit=3)
        if b and _person(b[2]) and not acronym(b[2]) and _namey(b[2]) and not any(_low(t) in _words() for t in b[2]) \
                and not _role_gap(s, b[1], m.start()):
            out.append((b[0], b[1]))
            for _ in range(3):  # a list of residents before it: "DHARMENDRA SINGH RAJAWAT SHRIKRISHAN TRIPATHI WALI"
                more = _backward(s, b[0], limit=3)
                if not more or not _surname_run(more[2]):
                    break
                out.append((more[0], more[1]))
                b = more
    out.extend(_route_names(s))
    # names listed next to a withheld one, also one withheld before ("Munnilal Yadav and [X] ke ghar")
    out.extend(_neighbours(s, out + [(m.start(), m.end()) for m in re.finditer(re.escape(MARKER), s)]))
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
    """The citizen export's gate for tender titles: a copy of `obj` with `mask` applied to the `title` of every
    tender-like object (a dict with `tender_id`), or to every `title` / `name` when `every_title` (the tenders/ files,
    and the cards of records made from a tender). A title with readable forms (`title_plain`, contract 2.34) goes
    through `tender_titles.withhold` instead: the names are withheld alike in the official and the readable titles.
    The store is masked already; this is the last line."""
    st = stats if stats is not None else {}

    def fix(v):
        m = mask(v)
        if m != v:
            st["titles"] = st.get("titles", 0) + 1
        return m

    def walk(o, tender=False):
        if isinstance(o, dict):
            t = tender or every_title or "tender_id" in o
            if t and "title_plain" in o and isinstance(o.get("title"), str):
                # a title with its readable forms: the same names withheld in all of them (tender_titles.withhold)
                from .tender_titles import withhold
                tp = o["title_plain"] if isinstance(o["title_plain"], dict) else None
                title, plain = withhold(o["title"], tp)
                if (title, plain) != (o["title"], tp):
                    st["titles"] = st.get("titles", 0) + 1
                o = {**o, "title": title, "title_plain": plain}
                return {k: (v if k in ("title", "title_plain") else fix(v) if k == "name" and isinstance(v, str)
                            else walk(v, tender)) for k, v in o.items()}
            return {k: (fix(v) if t and k in ("title", "name") and isinstance(v, str) else walk(v, tender))
                    for k, v in o.items()}
        if isinstance(o, list):
            return [walk(x, tender) for x in o]
        return o

    return walk(obj)

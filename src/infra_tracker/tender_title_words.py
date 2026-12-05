"""Word lists for readable tender titles (tender_titles.py): what may be expanded, fixed or translated, and which words
are ordinary words rather than names.

Every list here is curated by hand and reviewed against the stored titles (docs/architecture.md, "Readable tender
titles"). They serve two sides that must agree:

  - the rewrite: the rule-based cleanup (`tender_titles.clean_en`) uses ABBREVIATIONS and TYPOS, and the LLM prompt is
    given the same ABBREVIATIONS as the only short forms it may spell out;
  - the check (`tender_titles.problems`): a word of the official title that is in none of these lists is treated as a
    name (a place, road, village, scheme, office), and must be found again in the readable title.

So a word missing here makes the check stricter (a translated word looks like a dropped name: the readable title
falls back), never looser. Adding a word that can also be a name (Ram, Ganga) would make the check looser: don't.
"""
from __future__ import annotations


# ------------------------------------------------------------------------------------------------ abbreviations
# (official short form as a regex, English words, Hindi words). Only these may be spelled out; any other short form
# stays as written. The regexes are case-insensitive unless they start with (?-i:...). Where Hindi readers know the
# Latin letters better (NH, SH, CC), the Hindi side keeps them: the check accepts the letters or the words.
ABBREVIATIONS: list[tuple[str, str, tuple[str, ...]]] = [
    (r"(?-i:SR)", "special repair", ("विशेष मरम्मत",)),
    (r"S/R", "special repair", ("विशेष मरम्मत",)),
    (r"(?-i:AR)(?=\s*/\s*SR|\s+(?:of|on|to|work|and|&|MO)\b)", "annual repair", ("वार्षिक मरम्मत",)),
    (r"(?-i:MO)(?=\s+(?:to|of|on|in|various)\b)", "maintenance", ("रखरखाव",)),
    (r"Con\.?(?=\s+of\b)", "construction", ("निर्माण",)),
    (r"A/R", "annual repair", ("वार्षिक मरम्मत",)),
    (r"M/O", "maintenance of", ("का रखरखाव", "रखरखाव")),
    (r"R/M", "repair and maintenance", ("मरम्मत और रखरखाव",)),
    (r"M&R|M\s*&\s*R", "maintenance and repair", ("रखरखाव और मरम्मत",)),
    (r"R&M|R\s*&\s*M", "repair and maintenance", ("मरम्मत और रखरखाव",)),
    (r"O&M|O\s*&\s*M", "operation and maintenance", ("संचालन और रखरखाव",)),
    (r"C/O", "construction of", ("का निर्माण", "निर्माण")),
    (r"H/O", "house of", ("का मकान", "के मकान", "का घर", "के घर", "मकान", "घर")),
    (r"R/W(?:all)?", "retaining wall", ("रिटेनिंग वॉल", "प्रतिधारक दीवार")),
    (r"B/W(?:all)?", "breast wall", ("ब्रेस्ट वॉल",)),
    (r"P/L", "providing and laying", ("उपलब्ध कराना और बिछाना", "बिछाना")),
    (r"Pdg\.?", "providing", ("उपलब्ध कराना",)),
    (r"Wdg\.?", "widening", ("चौड़ीकरण",)),
    (r"Stg\.?", "strengthening", ("सुदृढ़ीकरण",)),
    (r"Imp\.", "improvement", ("सुधार",)),
    (r"Constt?n?\.(?=\S)|Constt?n?\.?(?![A-Za-z])", "construction", ("निर्माण",)),
    (r"Maint\.|Mtc\.", "maintenance", ("रखरखाव",)),
    (r"Distt?i?\.?(?=[\s,\-]|$)", "district", ("जिला", "ज़िला", "जनपद")),
    (r"Vill\.?(?=\s|$)", "village", ("गाँव", "गांव", "ग्राम")),
    (r"Govt\.?(?=\s|$)", "government", ("सरकारी", "सरकार")),
    (r"Pkg\.?(?=\s|-|\d|$)", "package", ("पैकेज",)),
    (r"Dn\.|Divn?\.", "division", ("मंडल", "प्रभाग", "डिवीजन")),
    (r"Sub[- ]Dn\.|Sub[- ]Divn?\.", "sub-division", ("उपमंडल", "उप-मंडल", "उपसंभाग")),
    (r"Qtrs?\.?(?=\s|$)", "quarters", ("आवास", "क्वार्टर")),
    (r"Resi\.", "residential", ("आवासीय",)),
    (r"Rd\.(?=\s|$)", "road", ("सड़क", "मार्ग")),
    (r"Km\.?|KMs?|Kms\.?", "km", ("किमी", "किमी.", "किलोमीटर")),
    (r"Mtrs?\.?|mtr", "m", ("मीटर", "मी.")),
    (r"Ch\.(?=\s*\d)", "chainage", ("चेनेज", "चैनेज")),
    (r"(?-i:[2468])\s?(?-i:L)", "{n}-lane", ("{n}-लेन",)),
    (r"(?-i:[2468])\s?-?\s?Lan(?:e|ing)", "{n}-lane", ("{n}-लेन",)),
    (r"Misc\.", "miscellaneous", ("विविध",)),
    (r"(?-i:FY)", "financial year", ("वित्तीय वर्ष", "वित्त वर्ष")),
    (r"Cons?\.?(?=\s*of\b)", "construction", ("निर्माण",)),
    (r"(?-i:OM)(?=\s+of\b)|O\s*and\s*M|(?-i:OnM)", "O&M", ("संचालन और रखरखाव", "संचालन एवं रखरखाव")),
    (r"(?-i:GP)", "gram panchayat", ("ग्राम पंचायत",)),
    (r"etc\.", "etc.", ("आदि",)),
    (r"Nos?\.(?=\s*\d)", "no.", ("सं.", "संख्या")),
    (r"(?-i:NH)", "NH", ("एनएच", "राष्ट्रीय राजमार्ग")),
    (r"(?-i:SH)", "SH", ("एसएच", "राज्य राजमार्ग")),
    (r"(?-i:MDR)", "MDR", ("प्रमुख जिला सड़क", "प्रमुख जिला मार्ग")),
    (r"(?-i:ODR)", "ODR", ("अन्य जिला सड़क", "अन्य जिला मार्ग")),
    (r"(?-i:PWD)|P\.W\.D\.?", "PWD", ("लोक निर्माण विभाग", "लोनिवि")),
    (r"(?-i:CC)|C\.C\.?", "CC", ("सीसी",)),
    (r"(?-i:RCC)|R\.C\.C\.?", "RCC", ("आरसीसी",)),
    (r"(?-i:PCC)|P\.C\.C\.?", "PCC", ("पीसीसी",)),
    (r"(?-i:BT)|B\.T\.", "BT", ("बीटी", "डामर")),
    (r"(?-i:ROB)", "ROB", ("आरओबी", "रेल ओवरब्रिज")),
    (r"(?-i:RUB)", "RUB", ("आरयूबी", "रेल अंडरब्रिज")),
    (r"(?-i:FOB)", "FOB", ("एफओबी", "फुट ओवरब्रिज")),
    (r"(?-i:DPR)", "DPR", ("डीपीआर", "विस्तृत परियोजना रिपोर्ट")),
    (r"(?-i:DGPS)", "DGPS", ("डीजीपीएस",)),
    (r"(?-i:PMGSY)", "PMGSY", ("पीएमजीएसवाई", "प्रधानमंत्री ग्राम सड़क योजना")),
    (r"(?-i:LT)", "LT", ("एलटी",)),
    (r"(?-i:HT)", "HT", ("एचटी",)),
    (r"(?-i:KV)|kv(?=\s)", "kV", ("केवी", "किलोवोल्ट")),
]

# what a lane count reads as in words ("four-lane" for 4L): the number check counts these words as their digit
LANE_WORDS = {"two": "2", "four": "4", "six": "6", "eight": "8"}
HI_LANE_WORDS = {"दो": "2", "चार": "4", "छह": "6", "छः": "6", "आठ": "8"}

# unambiguous misspellings of ordinary words (never of names): the official title keeps them; the readable one
# reads the word right. Keys are lower case; the case of the written word is kept.
TYPOS = {
    "lenght": "length", "lenth": "length", "specail": "special", "specil": "special",
    "maintanance": "maintenance", "maintainance": "maintenance", "maintenence": "maintenance",
    "maintenace": "maintenance", "maintanence": "maintenance", "maintinance": "maintenance",
    "maintence": "maintenance", "maintance": "maintenance", "maintenanace": "maintenance",
    "repaire": "repair", "repiar": "repair", "bunglow": "bungalow", "banglow": "bungalow",
    "muncipal": "municipal", "safty": "safety", "sefety": "safety", "diffrent": "different",
    "restoraton": "restoration", "restroration": "restoration", "strenthening": "strengthening",
    "strengthning": "strengthening", "strenthning": "strengthening", "strengthing": "strengthening",
    "verious": "various", "improvment": "improvement", "imporvement": "improvement", "rennovation": "renovation",
    "byepass": "bypass", "approch": "approach", "errection": "erection", "boundry": "boundary",
    "residencial": "residential", "coloney": "colony", "thermoplstice": "thermoplastic",
    "dismentling": "dismantling", "prepration": "preparation", "bituminious": "bituminous",
    "bitumenous": "bituminous", "conatruction": "construction", "constrution": "construction",
    "contruction": "construction", "consruction": "construction", "elcetronic": "electronic",
    "secreatariat": "secretariat", "carpetting": "carpeting", "agnecy": "agency", "facilty": "facility",
    "distrcit": "district", "secondry": "secondary", "coridore": "corridor", "coridor": "corridor",
    "defeact": "defect", "lability": "liability", "raod": "road", "widenning": "widening",
    "culvet": "culvert", "culvart": "culvert", "drianage": "drainage", "drainge": "drainage",
    "windening": "widening", "constrcuciton": "construction", "macdamization": "macadamisation",
    "constraction": "construction",
    "finacial": "financial", "balanc": "balance", "maintainenace": "maintenance", "constriction": "construction",
    "repairment": "repair", "imrpovement": "improvement", "infrastrure": "infrastructure",
    "brige": "bridge", "bridege": "bridge", "pannel": "panel", "chanel": "channel",
}

# English words for road works and their paperwork that the stored titles use (on top of the dictionary words in
# tender_words.txt). Lower case.
EN_INFRA = frozenset("""
road roads rd link marg path street lane lanes laning carriageway pavement footpath footpaths kerb kerbs median medians
bridge bridges culvert culverts causeway causeways flyover flyovers underpass overbridge underbridge rob rub fob viaduct
tunnel tunnels approach approaches junction junctions bypass bypasses ramp ramps interchange toll plaza plazas highway
highways expressway corridor corridors chainage km kms metre metres meter meters m mm cm sqm cum rmt dia diameter mould mold rubber bye
macadamization macadamisation macadamized empanelment godown godowns blackspot blackspots
construction constructing construct constructed repair repairs repairing renovation renewal maintenance maintaining
maintain upgradation upgrading upgrade improvement improvements widening strengthening reconstruction rehabilitation
restoration resurfacing surfacing carpeting overlay patch patches patchwork pothole potholes filling providing provide
laying lay supply supplying fixing installation installing erection shifting dismantling demolition removal clearance
survey surveys investigation investigations design designs drawing drawings estimate estimates detailed project report
consultancy consultant consultants supervision authority engineer independent proof checking safety audit
special annual periodic ordinary routine emergent emergency balance remaining leftover risk cost work works job jobs
bituminous bitumen asphalt concrete cement cc rcc pcc wbm gsb dbm sdbc bc wmm paver pavers interlocking tiles tile
block blocks brick bricks stone metal metalled gravel earthwork earth soil drain drains drainage nallah nala nali
sewer sewerage pipe pipes pipeline hume retaining breast parapet guard rail railing railings crash barrier barriers
signage signages sign signs marking markings thermoplastic studs lighting light lights pole poles electric electrical
electrification line lines shifting utility utilities cable cables transformer transformers substation kv lt ht
street streetlight streetlights solar led cctv camera cameras traffic signal signals
building buildings boundary wall walls compound gate gates fencing fence shed sheds office offices quarters residence
residential house houses colony colonies ward wards sector sectors block zone zones circle division subdivision
sub district districts tehsil taluka taluk village villages town city municipal municipality panchayat gram
state national rural urban area areas side sides left right hand lhs rhs both near from to and or of the a an in on
at by for with under upto up till via between along across including incl other others etc various different
existing new old proposed approach main major minor link connecting connectivity ghat hill hilly river canal
phase part parts package packages lot lots group section sections stretch stretches reach no nos number year years
call recall retender retendering tender tenders bid bids nit e tendering rate rates item contract contracts basis
mode epc ham bot dbfot tot omt annuity hybrid percentage
""".split())

# Hindi words in Latin letters (UP, MP, Bihar, Rajasthan titles) that are ordinary words, not names. Lower case.
HI_LATIN = frozenset("""
se tak ka ke ki ko me mein mai mei men main par pe pr aur evam evm avam awam tatha va wa hetu hote hue huye huwe hui
hokar hoker hota hoti taraf aage age piche peeche samne saamne pas paas nikat sameep wale wali wala sahit saath sath
marg maarg sadak sarak sadaka rasta raste gali galli path pul pulia puliya nali naali nala nalla nallah naala nahar
nirman nirmaan nirmad karya kary karye kaarya kaary kaam marammat maramat marmmat maramamt vishesh visesh
samanya samany anurakshan sanchalan navinikaran navnirman navinikaran chaudikaran chodikaran chaudeekaran
sudridhikaran sudrudhikaran sudradikaran pakki pakka kachchi kacchi kharanja khadanja khadanza interlocking
gram gaon gaun graam majra tola basti mohalla muhalla abadi bazar bajar chauraha tiraha chowk chouk
janpad jila jilla vikaskhand vikas khand block nagar nagr panchayat sabha kshetra kshetriya kshetra kshetr
sampark sampark mukhya mukhy pradhan antargat sthit sthal sthalo sthalon vibhinn varsho varsh varshik
evam nirmit nirmanadhin naya nai naye puraana purana anya jila zila
ghar makan dukan khet bagh baag talab talaab pokhar kuan mandir masjid vidyalaya vidyalay prathmik prathamik
uchch madhyamik inter college bhawan bhavan kendra sthan shamshan kabristan
ke liye liya kiye kiya karne karane kraya krit dwara bhag
navinikarn navinikaran kay shesh sesh deergh dirgh surakchatmak surakshatmak suraksha laghu setu makaan lambayi lambai
deewar diwar diwaar anurkashan rakh rakhaw rakhav ewam aadi adi bagal milate chaurahe marramat smbandhit sambandhit
eit int eent bhatta awadi aabadi ore beech baad ativrasti ativrishti aapda daiviye daivi bheesad bhishan chatigrast
kshatigrast grast distti pass petrol sthan dwar sahit varshiya vershiya warshik varshik
yojna yojana yojanantargat yojnaantargat yojnantergat mahayojana jane jaane aane vyavastha vayastha antergat antragat
antragath kee marge margh goan bhukhand naale nale chaudi chaude choudikaran chaudaikaran chaurikaran chaudayee awas
seema kariya karay avm yevam ewa anusuchit vidhyalay vidhyalaya vidyalya gher sahayak badhak sudhrikaran sudharikaran
suddhirikaran sudhar rajya adad vitya vidhyut vidyut vidhut patari patri pani barsh atyadhik samudayik bayee baye dayee
vikash rangai putai lepan jati vibhag vibhin hastantarit damrikaran damarikarn darwaje darvaje nawnirmad niraman niramn
sarkari swasthya atirikt galiyo galiya pravesh sameepvarti taq awashesh avshesh avadi prastavit jamin dono dhwar bhumi
mitti dharmik todane chaurah rakhhav adyonic prathamic nirmanadheen lekar sankhya karyalaya baithak pratham bahulya
adharbhut pichhde sanchalit suvidhao sthapit sthapana pradali mukhey punarvikas pradhikaran pathshala esthit isthit
ishthit dukaan satigrast chhatigrast swataya kul vasuli sulk lagai sahar sampoorn waale nidhi nigam molik andar jodna
prarambhik varg punah esthano vriksharopan paschim pashchimi isthapit lohe gumtiyon nilami pichhe arogya sansthan mandal
bageechon bagicha bageecha chardeevar chardiwari chaardiwari pahunch pahuch rabarmold
""".split())

# Hindi words in Devanagari that are ordinary words, not names: those the stored titles use and the ones a Hindi
# rewrite uses for road works.
HI_DEVA = frozenset("""
से तक का के की को में मे मैं पर और एवं तथा व हेतु होते हुए हुये हुई होकर तरफ ओर आगे पीछे सामने पास निकट समीप वाले वाली वाला
सहित साथ द्वारा लिए लिये अंतर्गत अन्तर्गत स्थित विभिन्न अन्य नया नई नए पुराना पुरानी मौजूदा प्रस्तावित
मार्ग मार्गों सड़क सड़कों सडक सड़के रास्ता गली पथ पुल पुलों पुलिया पुलियों नाली नालियों नाला नहर रोड लिंक संपर्क सम्पर्क
मुख्य प्रमुख राजमार्ग राष्ट्रीय राज्य जिला ज़िला जिले ज़िले ग्राम गांव गाँव गाँवों ब्लॉक विकासखंड विकासखण्ड तहसील नगर पंचायत
मोहल्ला बस्ती बाजार चौराहा तिराहा चौक वार्ड क्षेत्र इलाका मंडल प्रभाग उपमंडल उपसंभाग संभाग डिवीजन सब
निर्माण कार्य कार्यों काम मरम्मत विशेष सामान्य वार्षिक अनुरक्षण रखरखाव संचालन नवीनीकरण पुनर्निर्माण चौड़ीकरण चौडीकरण
सुदृढ़ीकरण सुदृढीकरण उन्नयन सुधार सुधारीकरण मजबूतीकरण सर्वे सर्वेक्षण डिज़ाइन डिजाइन जांच जाँच अध्ययन तैयार तैयारी परामर्श परामर्शदाता
आपूर्ति स्थापना लगाना बिछाना उपलब्ध कराना कराने करना करने हटाना शिफ्टिंग स्थानांतरण ध्वस्तीकरण तोड़ना पैच रिपेयर रिपेयरिंग
सीसी आरसीसी पीसीसी बीटी डामर डामरीकरण कंक्रीट सीमेंट गिट्टी मिट्टी इंटरलॉकिंग खड़ंजा ईंट पत्थर टाइल्स
किमी किलोमीटर मीटर मी लंबाई लम्बाई चौड़ाई चेनेज चैनेज पर लंबी लम्बी लेन
जंक्शन जंक्शनों इम्प्रूवमेंट भवन भवनों दीवार चारदीवारी बाउंड्री रिटेनिंग वॉल ब्रेस्ट प्रतिधारक कार्यालय आवास आवासीय क्वार्टर
विद्युत बिजली लाइन लाइनों खंभे खंभों पोल ट्रांसफार्मर ट्रांसफॉर्मर लाइट लाइटें स्ट्रीट सोलर संकेतक साइन बोर्ड चिह्न मार्किंग
सुरक्षा ऑडिट रेलिंग क्रैश बैरियर फुटपाथ ड्रेन ड्रेनेज सीवर पाइप पाइपलाइन ह्यूम
लोक विभाग लोनिवि सरकारी सरकार योजना परियोजना पैकेज भाग चरण खंड खण्ड लॉट समूह वर्ष साल पुनः निविदा कॉल दर
दाएं बाएं दोनों तरफ़ ओर किनारे शेष बचे बाकी बचा जोखिम लागत
केवी एलटी एचटी एनएच एसएच राष्ट्रीय एफओबी आरओबी आरयूबी डीपीआर डीजीपीएस पीएमजीएसवाई प्रधानमंत्री
आदि विविध सं संख्या नं नंबर
""".split())

# Abbreviations that stay in capitals (not expanded and not names); all other capitals-only words of an ALL-CAPS title
# are read as words or names.
ACRONYMS = frozenset("""
NH SH MDR ODR VR PWD CPWD APWD HPPWD NHAI NHIDCL MORTH MoRTH BRO CC RCC PCC BT WBM GSB DBM SDBC BC WMM DLC PQC
ROB RUB FOB DPR EPC HAM BOT DBFOT TOT OMT IE AE PMC PMGSY CRIF MGNREGA MGNREGS NREGA MPLADS MLALADS DMF DMFT RIDF
NABARD DGPS GPS GIS BOQ NIT RFP RFQ EOI LT HT KV KVA LED CCTV ITI CHC PHC AC DC UPS GI MS TMT CGI SITC AMC CAMC NOC
UP MP HP JK UK MLA MP GP NP NH-
""".split())

# Words that say what kind of work it is, where it is ("near", "opposite") and under which scheme (regexes,
# case-insensitive; Latin ones start at a word's start). A readable title may say one only when the official title
# says it (in any of these spellings, Hindi included), and must keep every one the official title says.
_W = r"(?<![A-Za-z])"
_D = "(?<![\u0900-\u097F])"  # a Devanagari word's start (योजना is not the end of परियोजना)
WORK_CONCEPTS: dict[str, tuple[str, ...]] = {
    "construction": (_W + r"construct", _W + r"reconst", _W + r"constrcuc", _W + r"const(?:n|t|tn|r)?\b",
                     _W + r"cons?\.?\s*of\b", _W + r"c/o\b", _W + r"nirma[and]", _W + r"nira?ma?n", _W + r"navnirman",
                     _W + r"nawnirma", "निर्माण", "निर्मित", _W + r"build(?:ing)?\s+(?:of|a|the|new)\b", "बनान"),
    "repair": (_W + r"repai?r", _W + r"repiar", _W + r"s/r\b", _W + r"a/r\b", _W + r"r/m\b", r"m\s*&\s*r\b",
               r"r\s*&\s*m\b", _W + r"mar+am+a?t", _W + r"marmmat", "मरम्मत", "रिपेयर", _W + r"patch", "पैच",
               _W + r"restor", _W + r"rectif", _W + r"pothole", "पुनर्स्थापन", "बहाली", "पुनर्बहाली"),
    "maintenance": (_W + r"maint", _W + r"mtc\b", _W + r"m/o\b", r"o\s*&\s*m\b", _W + r"r/m\b", r"m\s*&\s*r\b",
                    r"r\s*&\s*m\b", _W + r"anur\w{1,3}sh?an", "अनुरक्षण", "रखरखाव", "रख-रखाव", _W + r"upkeep",
                    _W + r"rakh\s*-?\s*rakh?a", r"o\s*and\s*m\b", r"(?-i:OM)(?=\s+of\b)", r"(?-i:O\s*N\s*M|OnM)\b"),
    "operation": (_W + r"operat", _W + r"sanchalan", "संचालन", "प्रचालन", r"o\s*&\s*m\b", r"o\s*and\s*m\b",
                  r"(?-i:OM)(?=\s+of\b)", r"(?-i:O\s*N\s*M|OnM)\b"),
    "survey": (_W + r"survey", _W + r"sarvekshan", "सर्वे", _W + r"investigation", _W + r"dgps\b"),
    "widening": (_W + r"widen", _W + r"windening", _W + r"wdg\b", _W + r"chau?d[ie]e?karan", _W + r"chodikaran",
                 "चौड़ीकरण", "चौडीकरण", _W + r"laning\b", r"(?:\d|two|four|six|eight)\s?-?\s?lan(?:e|ing)\b",
                 r"\d\s?l\b", r"(?:\d|दो|चार|छह|छः|आठ)\s?-?\s?लेन"),
    "strengthening": (_W + r"strength", _W + r"strenth", _W + r"stg\b", _W + r"sudri?d[hr]?i?karan", _W + r"sudrudhikaran",
                      "सुदृढ़ीकरण", "सुदृढीकरण", "मजबूतीकरण"),
    "renewal": (_W + r"renew", _W + r"navinikar", "नवीनीकरण", "नवीकरण", _W + r"resurfac", "सतहीकरण", _W + r"overlay",
                "ओवरले", _W + r"carpet", "कार्पेट", "कारपेट", _W + r"renovat", _W + r"rennovat"),
    "supply": (_W + r"suppl(?:y|ying|ied)\b", "आपूर्ति", _W + r"procure", _W + r"purchase"),
    "demolition": (_W + r"demoli", _W + r"dismantl", _W + r"dismentl", "ध्वस्त"),
    "consultancy": (_W + r"consult", "परामर्श", "सलाहकार", "अभियंता", _W + r"supervision", "पर्यवेक्षण", _W + r"proof\s+check",
                    _W + r"independent\s+engineer", _W + r"authority\s+engineer"),
    "design": (_W + r"design", "डिज़ाइन", "डिजाइन", _W + r"dpr\b", "डीपीआर", _W + r"detailed\s+project\s+report",
               "विस्तृत परियोजना"),
    "shifting": (_W + r"shift", "शिफ्ट", "स्थानांतरण", _W + r"relocat"),
    # where a work is, said of a place ("near the gas agency"): a rewrite may not add or drop one either
    "near": (_W + r"near\b", _W + r"nearby\b", _W + r"nr\.?(?=\s)", _W + r"nikat\b", _W + r"sameep\b", _W + r"paas\b",
             _W + r"ke\s+pass?\b", _W + r"adjacent", _D + "निकट", _D + "समीप", _D + "पास", "नज़दीक", "नजदीक"),
    "front": (_W + r"opposite\b", _W + r"opp\.(?=\s)", _W + r"in\s*front", _W + r"front\s+of\b", _W + r"saa?mne\b",
              _D + "सामने"),
    "behind": (_W + r"behind\b", _W + r"p[ie]{1,2}chh?e\b", _W + r"back\s*side\b", _W + r"rear\b", _D + "पीछे"),
    "beside": (_W + r"beside\b", _W + r"bagal\b", _D + "बगल"),
    # directions (a hamlet "purva / purwa" is a name, never "east")
    "east": (_W + r"east", _W + r"purab\b", _W + r"purbi\b", _D + "पूर्व", _D + "पूरब"),
    "west": (_W + r"west", _W + r"pashchim", _W + r"paschim", _D + "पश्चिम"),
    "north": (_W + r"north", _W + r"uttari\b", _D + "उत्तरी"),
    "south": (_W + r"south", _W + r"dakshin", _D + "दक्षिण"),
    # a scheme or programme the work is under ("under PMGSY", "State Plan", "Mukhyamantri ... Yojana")
    "scheme": (_W + r"scheme", _W + r"yoj[a]?na", _W + r"yojnaantargat", _W + r"programme", _W + r"program\b",
               _W + r"plan\b", _W + r"mission\b", _W + r"abhiyan", _D + "योजना", _D + "अभियान", _D + "मिशन",
               _D + "कार्यक्रम", _W + r"pmgsy", _W + r"mgnrega", _W + r"mplads?", _W + r"crif\b", _W + r"amrut\b"),
}

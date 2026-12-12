from __future__ import annotations

"""
Deity-Specific, Tradition-Relevant & Spiritual Inspiration Hashtag Engine
-------------------------------------------------------------------------
Builds non-repetitive, high-discovery Hindu devotional hashtag sets based on:
  1. Deity name & sacred epithets
  2. Festival / sacred temple / tradition relevance
  3. Hindu devotional audience keywords
  4. Spiritual inspiration keywords

Explicitly avoids generic/spammy tags (#FYP, #ForYou, #ViralReel, #GoodMorning)
and rotates combinations dynamically across consecutive posts.
"""

import json
import random
from app.models import Deity, Occasion

# Disallowed generic/repetitive or time-of-day tags
BLOCKED_GENERIC_OR_TIME_TAGS: set[str] = {
    "#viralreel",
    "#viral",
    "#viralpost",
    "#viralvideo",
    "#trending",
    "#trendingnow",
    "#trendingreels",
    "#creator",
    "#digitalcreator",
    "#explorepage",
    "#explore",
    "#fyp",
    "#foryou",
    "#fbreels",
    "#reelsindia",
    "#goodmorning",
    "#morningblessings",
    "#goodevening",
    "#monday",
    "#tuesday",
    "#wednesday",
    "#thursday",
    "#friday",
    "#saturday",
    "#sunday",
}

# Rich deity + festival + sacred tradition pools per canonical deity
DEITY_TRADITION_HASHTAGS: dict[str, list[str]] = {
    "ganesha": [
        "#LordGanesha", "#GanpatiBappaMorya", "#Siddhivinayak", "#Vighnaharta",
        "#VinayakaChaturthi", "#GaneshBhakti", "#Gajanana", "#OmGanGanapatayeNamah",
        "#Mahaganapati", "#ShreeGanesha",
    ],
    "shiva": [
        "#LordShiva", "#HarHarMahadev", "#OmNamahShivaya", "#MahadevBhakti",
        "#Bholenath", "#Kailashpati", "#MahaShivaratri", "#ShivaShakti",
        "#Neelkanth", "#Jyotirlinga",
    ],
    "shiva_family": [
        "#ShivaParivar", "#HarHarMahadev", "#UmaMaheshwara", "#KailashParivar",
        "#ShivaParvati", "#GauriShankar", "#OmNamahShivaya", "#SacredFamily",
    ],
    "vishnu": [
        "#LordVishnu", "#OmNamoNarayanaya", "#Srimannarayana", "#VaikunthaEkadashi",
        "#MahaVishnu", "#HariNarayan", "#VishnuBhakti", "#Padmanabha", "#Sheshashayi",
    ],
    "krishna": [
        "#LordKrishna", "#JaiShriKrishna", "#HareKrishna", "#RadheRadhe",
        "#KrishnaJanmashtami", "#VrindavanDham", "#BhagavadGita", "#Murlidhar",
        "#Govinda", "#KanhaBhakti",
    ],
    "bal_gopal": [
        "#BalGopal", "#LadduGopal", "#KanhaJi", "#KrishnaJanmashtami",
        "#VrindavanBhakti", "#GokulNandan", "#JaiShriKrishna", "#RadheKrishna",
    ],
    "radha_krishna": [
        "#RadhaKrishna", "#RadheKrishna", "#VrindavanDham", "#BarsanaDham",
        "#RadhaMadhav", "#DivineLove", "#KrishnaBhakti", "#PremMandir",
    ],
    "radha_rani": [
        "#RadhaRani", "#RadheRadhe", "#BarsanaDham", "#ShriRadha",
        "#Radhashtami", "#VrindavanBhakti", "#KishoriJi", "#RadhaVallabh",
    ],
    "rama": [
        "#JaiShriRam", "#LordRama", "#AyodhyaRam", "#SitaRam",
        "#RamNavami", "#RamayanaWisdom", "#MaryadaPurushottam", "#SriRama",
        "#RamaBhakti", "#RamDarbar",
    ],
    "hanuman": [
        "#JaiHanuman", "#Bajrangbali", "#SankatMochan", "#HanumanJayanti",
        "#AnjaneyaSwamy", "#PavanPutra", "#HanumanChalisa", "#JaiSiyaRam",
        "#VeerHanuman", "#RamBhaktHanuman",
    ],
    "durga": [
        "#MaaDurga", "#JaiMataDi", "#NavratriTradition", "#DurgaMaa",
        "#ShaktiPeeth", "#MahishasuraMardini", "#DeviBhakti", "#Jagadamba",
        "#AmbikaDevi", "#BhavaniMaa",
    ],
    "lakshmi": [
        "#MaaLakshmi", "#MahaLakshmi", "#Ashtalakshmi", "#VaralakshmiVratam",
        "#Gajalakshmi", "#LakshmiNarayan", "#DeepavaliTradition", "#DeviKripa",
        "#SriLakshmiDevi", "#AbundanceAndGrace",
    ],
    "saraswati": [
        "#MaaSaraswati", "#VasantPanchami", "#SaraswatiDevi", "#VeenaPani",
        "#SharadaMata", "#VidyaDevi", "#Vagdevi", "#WisdomAndGrace",
        "#SacredKnowledge", "#SaraswatiVandana",
    ],
    "parvati": [
        "#MaaParvati", "#GauriMaa", "#ShivaParvati", "#AnnapurnaDevi",
        "#UmaMaheshwari", "#DeviShakti", "#GauriShankar", "#SacredMother",
    ],
    "kali": [
        "#MaaKali", "#MahaKali", "#DakshineswarKali", "#JaiMaaKali",
        "#KaliPujaTradition", "#AdyaShakti", "#KalikaDevi", "#DivineProtection",
    ],
    "venkateswara": [
        "#SriVenkateswara", "#TirupatiBalaji", "#GovindaGovinda", "#TirumalaDarshan",
        "#OmNamoVenkatesaya", "#SrinivasaGovinda", "#Brahmotsavam", "#SevenHills",
        "#Venkataramana", "#PerumalBhakti",
    ],
    "murugan": [
        "#LordMurugan", "#OmSaravanaBhava", "#SubrahmanyaSwamy", "#Kartikeya",
        "#ThaipusamTradition", "#SkandaSashti", "#VelMuruga", "#PalaniMurugan",
        "#Shanmukha", "#MuruganBhakti",
    ],
    "ayyappa": [
        "#SwamiAyyappa", "#SwamiyeSaranamAyyappa", "#SabarimalaDarshan", "#DharmaSastha",
        "#MandalaPuja", "#MakaraVilakku", "#Manikandan", "#AyyappaBhakti",
    ],
    "jagannath": [
        "#LordJagannath", "#JaiJagannath", "#PuriJagannath", "#RathYatraTradition",
        "#JagannathDham", "#BalabhadraSubhadra", "#MahaprabhuJagannath", "#UtkalCulture",
    ],
    "brahma": [
        "#LordBrahma", "#BrahmaDev", "#PushkarTemple", "#VedicWisdom",
        "#ChaturmukhaBrahma", "#SacredCreation", "#TrimurtiTradition", "#SanatanVedas",
    ],
    "narasimha": [
        "#LakshmiNarasimha", "#NarasimhaSwamy", "#NarasimhaJayanti", "#Ahobilam",
        "#YadadriDarshan", "#Simhachalam", "#UgraNarasimha", "#VishnuAvatar",
        "#BhaktaPrahlada", "#SriNarasimha",
    ],
    "nataraja": [
        "#LordNataraja", "#ChidambaramNataraja", "#CosmicDance", "#ShivaTandava",
        "#SacredBronzeArt", "#MahadevArt", "#IndianTempleArt", "#OmNamahShivaya",
    ],
    "surya": [
        "#SuryaDev", "#SuryaNarayana", "#OmSuryayaNamah", "#RathaSaptami",
        "#KonarkSunTemple", "#AdityaHrudayam", "#SolarGrace", "#VedicHeritage",
    ],
    "dattatreya": [
        "#SriDattatreya", "#GurudevDatta", "#DigambaraDatta", "#DattaJayanti",
        "#AvadhootaChintan", "#TrimurtiSwaroop", "#DattatreyaSwamy", "#GuruKripa",
    ],
    "vittala": [
        "#LordVitthal", "#Panduranga", "#VithobaMauli", "#PandharpurWari",
        "#AshadhiEkadashi", "#VitthalRukmini", "#RamKrishnaHari", "#AbhangBhakti",
    ],
    "shirdi_sai": [
        "#ShirdiSaiBaba", "#OmSaiRam", "#SabkaMalikEk", "#ShraddhaSaburi",
        "#SaiBabaBlessings", "#ShirdiDarshan", "#SadguruSai", "#SaiKripa",
    ],
    "navagraha": [
        "#Navagraha", "#NavagrahaDarshan", "#VedicTradition", "#CosmicHarmony",
        "#NavagrahaTemples", "#SanatanaTradition", "#SacredAstrology", "#DivineBalance",
    ],
}

HINDU_DEVOTIONAL_AUDIENCE_TAGS = [
    "#SanatanaDharma",
    "#HinduDevotional",
    "#BhaktiMarg",
    "#TempleDarshan",
    "#BharatHeritage",
    "#VedicCulture",
    "#HinduTemples",
    "#SacredIndia",
    "#SanatanSanskriti",
    "#DevotionalIndia",
    "#DivineDarshan",
    "#HinduTradition",
    "#BhaktiRas",
    "#IndianSpirituality",
    "#HinduGods",
    "#DailyDarshan",
]

SPIRITUAL_INSPIRATION_TAGS = [
    "#DivineGrace",
    "#InnerPeace",
    "#SacredMantra",
    "#SpiritualAwakening",
    "#PositiveVibrations",
    "#SoulfulDevotion",
    "#DharmaPath",
    "#PeaceAndHarmony",
    "#DivineBlessings",
    "#FaithAndDevotion",
    "#MeditationAndPeace",
    "#GraceOfGod",
    "#SacredEnergy",
    "#SpiritualJourney",
    "#TempleVibes",
    "#SacredArt",
]


def _parse_json_list(raw: str | None) -> list[str]:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list):
            return [str(x).strip() for x in parsed if str(x).strip()]
    except Exception:
        pass
    return []


def _normalize_tag(tag: str) -> str:
    t = tag.strip().replace(" ", "")
    if not t:
        return ""
    if not t.startswith("#"):
        t = "#" + t
    return t


def _is_clean_devotional_tag(tag: str) -> bool:
    low = (tag or "").strip().lower()
    if not low or low in BLOCKED_GENERIC_OR_TIME_TAGS:
        return False
    # Exclude weekday/date/time hashtags
    for bad_sub in ("morning", "evening", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"):
        if bad_sub in low:
            return False
    return True


def build_hashtags(
    deity: Deity,
    occasion: Occasion | None = None,
    count: int = 12,
    shuffle: bool = True,
    avoid_tags: set[str] | None = None,
) -> list[str]:
    """
    Builds a balanced, non-repetitive set of deity-specific, festival/tradition-relevant,
    Hindu devotional audience, and spiritual inspiration hashtags — strictly avoiding generic
    spam tags (#FYP, #ViralReel) and time/day tags (#GoodMorning, #Monday).
    """
    count = max(6, min(18, count))
    avoid_low = {t.strip().lower() for t in (avoid_tags or set()) if t}

    raw_deity = [_normalize_tag(t) for t in _parse_json_list(deity.hashtags_json)]
    tradition_tags = list(DEITY_TRADITION_HASHTAGS.get(deity.id, []))
    deity_pool = [t for t in (tradition_tags + raw_deity) if _is_clean_devotional_tag(t)]

    occ_pool = (
        [t for t in (_normalize_tag(x) for x in _parse_json_list(occasion.hashtags_json)) if _is_clean_devotional_tag(t)]
        if occasion
        else []
    )
    audience_pool = list(HINDU_DEVOTIONAL_AUDIENCE_TAGS)
    spiritual_pool = list(SPIRITUAL_INSPIRATION_TAGS)

    def _order_fresh_first(pool: list[str], keep_first: int = 0) -> list[str]:
        head = pool[:keep_first]
        tail = list(pool[keep_first:])
        if shuffle:
            random.shuffle(tail)
        # Prioritize tags not used in recent posts so consecutive posts never repeat sets
        fresh = [t for t in tail if t.lower() not in avoid_low]
        reused = [t for t in tail if t.lower() in avoid_low]
        return head + fresh + reused

    deity_pool = _order_fresh_first(deity_pool, keep_first=2)
    occ_pool = _order_fresh_first(occ_pool)
    audience_pool = _order_fresh_first(audience_pool)
    spiritual_pool = _order_fresh_first(spiritual_pool)

    picked: list[str] = []
    seen: set[str] = set()

    def add_from(pool: list[str], limit: int) -> None:
        added = 0
        for item in pool:
            if not item or not _is_clean_devotional_tag(item):
                continue
            low = item.lower()
            if low in seen:
                continue
            seen.add(low)
            picked.append(item)
            added += 1
            if added >= limit or len(picked) >= count:
                return

    if count >= 12:
        # Balanced 4-pillar formula:
        # 5-6 deity + tradition/festival tags + 1-2 occasion tags + 3 Hindu devotional audience + 3 spiritual inspiration
        add_from(deity_pool, 6)
        add_from(occ_pool, 2)
        add_from(audience_pool, 3)
        add_from(spiritual_pool, 3)
        add_from(deity_pool + audience_pool + spiritual_pool, count - len(picked))
    else:
        add_from(deity_pool, min(max(4, count // 2), 6))
        add_from(occ_pool, 1)
        add_from(audience_pool, 2)
        add_from(spiritual_pool, count - len(picked))

    return picked[:count]

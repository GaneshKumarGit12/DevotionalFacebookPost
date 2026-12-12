from __future__ import annotations

import json
import random
import re
import httpx

from app.config import DATA_DIR, settings
from app.models import Deity, Occasion
from app.services.hashtags import build_hashtags

_TEMPLATE_CACHE: dict | None = None

# Strictly strip any Day, Date, or Time-of-Day tokens from devotional post content
_DAY_DATE_TIME_SCRUB_PATTERNS = [
    re.compile(r"\b(good\s+morning|good\s+evening|good\s+night|good\s+afternoon|subhodayam|suprabhat)\b[!.,:\s]*", re.IGNORECASE),
    re.compile(r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b[\s—–-]*", re.IGNORECASE),
    re.compile(r"\b\d{1,2}[:.]\d{2}\s*(am|pm|ist|utc)\b", re.IGNORECASE),
    re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-]\d{2,4}\b"),
    re.compile(r"\b(january|february|march|april|may|june|july|august|september|october|november|december)\s+\d{1,2}(?:st|nd|rd|th)?(?:,?\s*\d{4})?\b", re.IGNORECASE),
    re.compile(r"(శుభోదయం|శుభ\s*సాయంత్రం|శుభ\s*రాత్రి|సోమవారం|మంగళవారం|బుధవారం|గురువారం|శుక్రవారం|శనివారం|ఆదివారం)[!.,:\s]*"),
    re.compile(r"(सुप्रभात|शुभ\s*प्रभात|शुभ\s*रात्रि|सोमवार|मंगलवार|बुधवार|गुरुवार|शुक्रवार|शनिवार|रविवार)[!.,:\s]*"),
]


def strip_day_date_time_text(text: str) -> str:
    """Removes any accidental Day, Date, or Time-of-Day phrasing while preserving clean formatting."""
    cleaned = text or ""
    for pat in _DAY_DATE_TIME_SCRUB_PATTERNS:
        cleaned = pat.sub("", cleaned)
    # Normalize any double spaces inside lines while preserving intentional paragraph breaks
    lines = [re.sub(r"[ \t]{2,}", " ", ln).strip() for ln in cleaned.splitlines()]
    return "\n".join(lines).strip()


def _get_templates() -> dict:
    global _TEMPLATE_CACHE
    if _TEMPLATE_CACHE is None:
        _TEMPLATE_CACHE = json.loads((DATA_DIR / "templates.json").read_text(encoding="utf-8"))
    return _TEMPLATE_CACHE


def get_supported_languages() -> list[str]:
    return _get_templates().get("languages", ["Telugu", "English", "Hindi"])


# Deity-specific devotional insights (timeless — zero Day/Date/Time mentions!)
DEITY_UNIQUE_INSIGHTS_TE: dict[str, list[str]] = {
    "ganesha": [
        "విఘ్నాలను తొలగించి శుభారంభాలను ప్రసాదించే శ్రీ మహాగణపతి కృప మీ కుటుంబంపై ఎల్లప్పుడూ ఉండాలి.",
        "బుద్ధి, సిద్ధి మరియు జ్ఞానానికి అధిపతి అయిన వినాయకుడి స్మరణతో ప్రతి సత్కార్యం సఫలమవుతుంది.",
        "తొలి పూజలు అందుకునే గజాననుడి ఆశీస్సులు మీ ఇంట సుఖసంతోషాలను నింపాలి.",
    ],
    "shiva": [
        "కైలాసనాథుడైన మహాదేవుని ధ్యానంతో మనసుకు అనంతమైన ప్రశాంతత, ధైర్యం లభిస్తాయి.",
        "సకల చరాచర జగత్తుకు మూలమైన భోళాశంకరుని కరుణ మీ జీవితాన్ని కాంతివంతం చేయాలి.",
        "ఓం నమః శివాయ అనే పంచాక్షరీ మంత్రం భక్తులకు రక్షణ కవచంలా తోడుగా నిలుస్తుంది.",
    ],
    "shiva_family": [
        "శివపార్వతుల అన్యోన్య అనుగ్రహం మీ కుటుంబంలో ప్రేమ, ఐక్యత మరియు శాంతిని నింపాలి.",
        "కైలాస పరివార దర్శనం ఇంట్లో ఆనందం, ఆరోగ్యం మరియు శుభాలను తీసుకువస్తుంది.",
    ],
    "vishnu": [
        "సకల లోకాలను రక్షించే శ్రీ మహావిష్ణువు కృపతో ధర్మం, శాంతి మరియు సమృద్ధి మీ ఇంట విలసిల్లాలి.",
        "వైకుంఠనాథుడైన శ్రీమన్నారాయణుని నామస్మరణ హృదయానికి అపారమైన ధైర్యాన్ని ఇస్తుంది.",
    ],
    "krishna": [
        "భగవద్గీత ద్వారా కర్మయోగ మార్గాన్ని బోధించిన శ్రీకృష్ణుని అనుగ్రహం మీకు సదా మార్గదర్శకంగా ఉండాలి.",
        "మురళీధరుడైన గోపాలుని మధుర స్మరణ జీవితంలోని ప్రతి కష్టాన్ని సులభంగా అధిగమించే శక్తినిస్తుంది.",
        "బృందావన విహారి కన్నయ్య కరుణతో మీ ఇంట ప్రేమ, ఆనందం వెల్లివిరియాలి.",
    ],
    "bal_gopal": [
        "చిన్ని కృష్ణయ్య చిరునవ్వులా మీ జీవితం ఎల్లప్పుడూ పవిత్ర ఆనందంతో నిండాలి.",
        "లడ్డూ గోపాలుని భక్తితో ఆరాధిస్తే ఇంట ఎప్పుడూ శుభం, వాత్సల్యం నెలకొంటాయి.",
    ],
    "radha_krishna": [
        "రాధాకృష్ణుల దివ్య ప్రేమ మరియు భక్తి తత్వం హృదయాన్ని నిర్మలంగా, శాంతియుతంగా ఉంచుతుంది.",
        "బృందావన ధామంలోని రాధామాధవుల ఆశీస్సులు మీ జీవితంలో మధురమైన శుభాలను నింపాలి.",
    ],
    "radha_rani": [
        "కరుణామయి శ్రీ రాధారాణి కృపాకటాక్షాలతో భక్తి మార్గం మరింత ప్రకాశవంతమవుతుంది.",
        "బృందావనేశ్వరి రాధాదేవి స్మరణ మనసుకు అపారమైన శాంతిని, ఆనందాన్ని ప్రసాదిస్తుంది.",
    ],
    "rama": [
        "సత్యం, ధర్మం మరియు మర్యాదకు ప్రతీక అయిన శ్రీరామచంద్రుని నామం సకల శుభాలను ప్రసాదిస్తుంది.",
        "అయోధ్యారాముని ఆదర్శ జీవితం ప్రతి భక్తుడికి నిజాయితీ మరియు ధైర్యాన్ని నేర్పుతుంది.",
        "సీతారాముల అనుగ్రహం మీ కుటుంబానికి ఎల్లప్పుడూ రక్షణగా నిలవాలి.",
    ],
    "hanuman": [
        "అపారమైన భక్తి, బలం మరియు నిస్వార్థ సేవకు ప్రతీక అయిన శ్రీ ఆంజనేయుడు భక్తులను సదా కాపాడుతాడు.",
        "సంకటమోచనుడైన హనుమంతుని స్మరణతో భయం తొలగి, ఆత్మవిశ్వాసం పెరుగుతుంది.",
    ],
    "durga": [
        "దుష్ట శిక్షణ, శిష్ట రక్షణ చేసే జగన్మాత శ్రీ దుర్గాదేవి అనుగ్రహం మీకు అజేయమైన ధైర్యాన్ని ప్రసాదించాలి.",
        "శక్తి స్వరూపిణి అమ్మవారి కరుణతో జీవితంలోని ప్రతి అడ్డంకి తొలగిపోతుంది.",
    ],
    "lakshmi": [
        "ఐశ్వర్యం, సౌభాగ్యం మరియు సాత్విక సంపదను ప్రసాదించే శ్రీ మహాలక్ష్మి అమ్మవారి కృప మీ ఇంట నిండాలి.",
        "పద్మవాసిని లక్ష్మీదేవి ఆశీస్సులతో మీ కుటుంబం ఎల్లప్పుడూ సుఖశాంతులతో వర్ధిల్లాలి.",
    ],
    "saraswati": [
        "విద్య, కళలు మరియు సద్బుద్ధిని ప్రసాదించే వాగ్దేవి శ్రీ సరస్వతి అమ్మవారి కృప అందరిపై ఉండాలి.",
        "వీణాపాణి శారదామాత స్మరణతో జ్ఞానం, వివేకం మరియు సృజనాత్మకత వికసిస్తాయి.",
    ],
    "parvati": [
        "కరుణ, మాతృప్రేమ మరియు శక్తికి ప్రతీక అయిన శ్రీ పార్వతీదేవి కృప మీ కుటుంబానికి రక్షణగా ఉండాలి.",
        "జగజ్జనని గౌరీదేవి అనుగ్రహంతో ఇంట ఎల్లప్పుడూ సౌభాగ్యం, శాంతి నెలకొనాలి.",
    ],
    "kali": [
        "అజ్ఞానాన్ని, భయాన్ని తొలగించి ధర్మాన్ని రక్షించే శ్రీ మహాకాళి అమ్మవారి శక్తి భక్తులకు అండగా నిలుస్తుంది.",
        "మాతృస్వరూపిణి కాళీమాత కరుణతో మనసులో స్థైర్యం, జీవితంలో శుభం కలుగుతాయి.",
    ],
    "venkateswara": [
        "కలియుగ ప్రత్యక్ష దైవమైన తిరుమల శ్రీ వేంకటేశ్వర స్వామి కృపతో మీ ఇంట శాంతి, సమృద్ధి వెల్లివిరియాలి.",
        "ఏడుకొండలవాడైన శ్రీనివాసుని నామస్మరణ హృదయానికి అపారమైన భరోసా, ఆనందాన్ని ఇస్తుంది.",
    ],
    "murugan": [
        "జ్ఞాన శక్తియైన వేల్ ధరించిన శ్రీ సుబ్రహ్మణ్య స్వామి అనుగ్రహం విజయాలను, ధైర్యాన్ని ప్రసాదిస్తుంది.",
        "మయూర వాహనుడైన కార్తికేయుని స్మరణతో మనసులోని సందేహాలు తొలగి స్పష్టత కలుగుతుంది.",
    ],
    "ayyappa": [
        "ధర్మశాస్త అయిన శబరిమల శ్రీ అయ్యప్ప స్వామి అనుగ్రహం భక్తులకు క్రమశిక్షణ, శాంతి మరియు రక్షణను ప్రసాదిస్తుంది.",
        "స్వామియే శరణం అయ్యప్ప అనే పవిత్ర నామం మనసును నిర్మలంగా, ధృఢంగా ఉంచుతుంది.",
    ],
    "jagannath": [
        "విశ్వనాథుడైన పూరీ శ్రీ జగన్నాథుని దివ్య దర్శనం భక్తుల హృదయాలను ఆనందంతో నింపుతుంది.",
        "జగన్నాథ, బలభద్ర, సుభద్రాదేవి కృపాకటాక్షాలతో లోకమంతా సుభిక్షంగా ఉండాలి.",
    ],
    "brahma": [
        "వేదజ్ఞానం మరియు సృష్టితత్వానికి ప్రతీక అయిన బ్రహ్మదేవుని అనుగ్రహంతో సద్బుద్ధి, వివేకం వికసించాలి.",
        "సృష్టికర్త బ్రహ్మదేవుని స్మరణ జీవితంలో సృజనాత్మకతను, పవిత్ర ఆలోచనలను ప్రేరేపిస్తుంది.",
    ],
    "narasimha": [
        "భక్త ప్రహ్లాదుని రక్షించిన శ్రీ లక్ష్మీ నరసింహ స్వామి కరుణ భక్తులకు అభయాన్ని, ధైర్యాన్ని ప్రసాదిస్తుంది.",
        "స్తంభోద్భవుడైన నరసింహ స్వామి స్మరణతో భయం తొలగి, కుటుంబంలో శుభం మరియు శాంతి వెల్లివిరిస్తాయి.",
    ],
    "surya": [
        "సప్తాశ్వ రథారూఢుడైన సూర్యభగవానుని తేజస్సు మీ జీవితంలో ఆరోగ్యం, చైతన్యం మరియు కొత్త ఉత్సాహాన్ని నింపాలి.",
        "ప్రత్యక్ష దైవమైన ఆదిత్యునికి నమస్కరించడం మనసుకు స్పష్టతను, జీవితానికి శుభాన్ని ప్రసాదిస్తుంది.",
    ],
    "nataraja": [
        "సృష్టి, స్థితి, లయలకు ప్రతీక అయిన శ్రీ నటరాజ స్వామి ఆనంద తాండవం జీవితంలో సమతుల్యతను నేర్పుతుంది.",
        "చిదంబరేశ్వరుడైన నటరాజు స్మరణ కళాస్ఫూర్తిని, అంతర్గత శాంతిని అందిస్తుంది.",
    ],
    "dattatreya": [
        "బ్రహ్మ, విష్ణు, మహేశ్వరుల సమైక్య స్వరూపమైన శ్రీ దత్తాత్రేయ స్వామి సద్గురువుగా భక్తులను నడిపిస్తాడు.",
        "దిగంబర దత్తగురువు ఆశీస్సులు మీ జీవితంలో జ్ఞానం, వినయం మరియు శాంతిని ప్రసాదించాలి.",
    ],
    "vittala": [
        "పండరీపుర నాథుడైన శ్రీ విఠల పాండురంగని భక్తి హృదయంలో వినయాన్ని, అంతులేని శాంతిని నింపుతుంది.",
        "రుక్మిణీ పాండురంగని కృపాకటాక్షాలతో మీ ఇంట ఎల్లప్పుడూ ఆనందం, ధర్మం వర్ధిల్లాలి.",
    ],
    "shirdi_sai": [
        "శ్రద్ధ మరియు సబూరి బోధించిన షిర్డీ శ్రీ సాయిబాబా కరుణ ప్రతి భక్తుడికి తోడుగా నిలుస్తుంది.",
        "సద్గురు సాయిబాబా ఆశీస్సులతో మీ హృదయంలో ప్రశాంతత, కుటుంబంలో సౌఖ్యం నెలకొనాలి.",
    ],
    "navagraha": [
        "సమస్త గ్రహ దేవతలైన నవగ్రహాల అనుగ్రహంతో జీవితంలో సమతుల్యత, శాంతి మరియు శుభ ఫలితాలు కలగాలి.",
        "సనాతన సంప్రదాయంలో నవగ్రహ ఆరాధన మనసుకు స్థైర్యాన్ని, కుటుంబంలో సౌభాగ్యాన్ని ప్రసాదిస్తుంది.",
    ],
}

EXTRA_REFLECTIONS_TE = [
    "నిర్మలమైన భక్తితో చేసే ఒక్క నమస్కారం హృదయానికి అపారమైన శక్తిని ఇస్తుంది.",
    "మంచి ఆలోచనలు, కృతజ్ఞతతో ముందుకు సాగితే ప్రతి అడుగు శుభంగా మారుతుంది.",
    "దైవ స్మరణ మనలోని చింతలను తొలగించి సానుకూల శక్తిని మేల్కొలుపుతుంది.",
    "కుటుంబంలోని పెద్దల ఆశీస్సులతో, దైవ కృపతో జీవితం ఆనందంగా సాగాలి.",
    "నిరంతర దైవ నామస్మరణతో జీవితంలో ప్రశాంతత స్వయంగా వెతుక్కుంటూ వస్తుంది.",
    "ధర్మ మార్గంలో నడిచే వారికి భగవంతుని అండ ఎల్లప్పుడూ తోడుగా ఉంటుంది.",
    "భక్తి, సహనం మరియు దయతో నిండిన హృదయంలోనే భగవంతుడు నివసిస్తాడు.",
    "మీ ఇంట్లో సుఖసంతోషాలు, ఆరోగ్యం మరియు శాంతి ఎల్లప్పుడూ విలసిల్లాలని ప్రార్థిద్దాం.",
]

EXTRA_REFLECTIONS_EN = [
    "May calm devotion and gratitude guide every path you choose in life.",
    "Sacred remembrance fills the heart with clarity, humility, and inner strength.",
    "Where faith, kindness, and dharma walk together, inner peace naturally follows.",
    "May divine grace watch over your family with good health, harmony, and quiet joy.",
    "Take a peaceful moment to offer prayers and share warm blessings with loved ones.",
    "May sacred temple energy inspire patience, courage, and auspicious harmony.",
]


def _template_caption(
    deity: Deity,
    occasion: Occasion | None,
    language: str,
    include_ai_disclosure: bool = False,
) -> str:
    tpl_root = _get_templates().get("templates", {})
    lang_pack = tpl_root.get(language) or tpl_root.get("English")

    # Never inject weekday/time labels from occasion names into timeless post content
    raw_occ_name = occasion.name if occasion else "Devotional Blessings"
    occ_name = strip_day_date_time_text(raw_occ_name) or "Devotional Blessings"
    raw_occ_greeting = occasion.greeting if occasion else "Divine Blessings!"
    occ_greeting = strip_day_date_time_text(raw_occ_greeting) or "Divine Blessings!"

    is_devi = (deity.filter_group or "").lower() == "devi" or "devi" in (deity.category or "").lower()
    ctx = {
        "deity": deity.name,
        "short_name": deity.short_name,
        "occasion_name": occ_name,
        "occasion_greeting": occ_greeting,
        "mantra": deity.mantra,
        "honorific_te": "అమ్మవారు" if is_devi else "స్వామి",
        "honorific_tenglish": "Ammavaru" if is_devi else "Swamy",
    }

    greeting = random.choice(lang_pack["greetings"]).format(**ctx)
    body = random.choice(lang_pack["bodies"]).format(**ctx)
    blessing = random.choice(lang_pack["blessings"]).format(**ctx)
    cta = random.choice(lang_pack["ctas"]).format(**ctx)

    # Inject a unique deity-specific sacred insight + varied reflection so no two posts repeat text
    insight = ""
    extra_ref = ""
    if language == "Telugu":
        deity_pool = DEITY_UNIQUE_INSIGHTS_TE.get(deity.id, [])
        if deity_pool:
            insight = random.choice(deity_pool)
        extra_ref = random.choice(EXTRA_REFLECTIONS_TE)
    else:
        extra_ref = random.choice(EXTRA_REFLECTIONS_EN)

    body_block = f"{insight} {extra_ref}".strip() if insight else f"{body} {extra_ref}".strip()

    lines = [
        greeting,
        "",
        body_block,
        "",
        f"🕉️ Mantra: {deity.mantra}",
        f"✨ {blessing}",
        "",
        cta,
    ]
    if include_ai_disclosure:
        lines.extend(["", "🎨 Devotional artwork created with AI."])
    return strip_day_date_time_text("\n".join(lines))


async def _try_gemini_caption(deity: Deity, occasion: Occasion | None, language: str) -> str | None:
    api_key = (settings.gemini_api_key or "").strip()
    if not api_key:
        return None
    prompt = (
        f"Write a professional, emotionally positive, natural, and respectful Facebook devotional post in {language} "
        f"about {deity.name}. Include: warm devotional greeting, 2-3 lines of deity-specific spiritual meaning, "
        f"the mantra '{deity.mantra}', a brief family blessing, and a gentle shareable call-to-action. "
        "CRITICAL RULES: Do NOT display any Day (Monday-Sunday), Date, Month, Year, or Time-of-Day "
        "(no Good Morning, Good Evening, timestamps). Max 110 words. No miracle claims or engagement bait. "
        "Do not include hashtags (added separately). Return plain formatted text only."
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={api_key}"
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.post(
                url,
                json={"contents": [{"parts": [{"text": prompt}]}]},
            )
            r.raise_for_status()
            data = r.json()
            text = strip_day_date_time_text(data["candidates"][0]["content"]["parts"][0]["text"].strip())
            if len(text) > 30:
                return text
    except Exception:
        return None
    return None


async def _try_ollama_caption(deity: Deity, occasion: Occasion | None, language: str) -> str | None:
    base_url = (settings.ollama_url or "").strip().rstrip("/")
    if not base_url:
        return None
    prompt = (
        f"Write a warm, natural, respectful Facebook devotional post in {language} about {deity.name}. "
        f"Include devotional greeting, 2 lines of spiritual meaning, mantra '{deity.mantra}', blessing, and CTA. "
        "Do NOT mention any Day, Date, or Time (no Good Morning/Evening/weekdays). "
        "Max 100 words, no hashtags, no miracle claims. Output plain text only."
    )
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            r = await client.post(
                f"{base_url}/api/generate",
                json={"model": settings.ollama_model, "prompt": prompt, "stream": False},
            )
            r.raise_for_status()
            text = strip_day_date_time_text((r.json().get("response") or "").strip())
            if len(text) > 30:
                return text
    except Exception:
        return None
    return None


async def generate_caption_and_hashtags(
    deity: Deity,
    occasion: Occasion | None = None,
    language: str = "Telugu",
    mode: str = "template",
    include_ai_disclosure: bool = False,
    hashtag_count: int = 12,
    recent_hashtags: set[str] | None = None,
) -> tuple[str, list[str]]:
    caption: str | None = None
    if mode == "llm":
        caption = await _try_gemini_caption(deity, occasion, language)
        if not caption:
            caption = await _try_ollama_caption(deity, occasion, language)
        if caption and include_ai_disclosure:
            caption = caption.rstrip() + "\n\n🎨 Devotional artwork created with AI."

    if not caption:
        caption = _template_caption(deity, occasion, language, include_ai_disclosure=include_ai_disclosure)

    caption = strip_day_date_time_text(caption)
    hashtags = build_hashtags(
        deity=deity,
        occasion=occasion,
        count=hashtag_count,
        shuffle=True,
        avoid_tags=recent_hashtags,
    )
    return caption, hashtags

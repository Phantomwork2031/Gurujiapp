"""
Guruji's safety rules, enforced in CODE (not just by asking the AI nicely).

INPUT checks (before the AI sees the message):
  - crisis   : distress / hopelessness / self-harm  -> no reading; caring reply
               with the Tele-MANAS helpline; chat paused; owner alerted
  - minor    : user says they're under 18          -> never offer membership
  - asks_ai  : "are you human / real / a robot?"    -> reply MUST say "AI"
  - topics   : health, death, accident, pregnancy, legal, money questions
               -> AI is told not to predict; reply MUST point to a professional

OUTPUT checks (before the user sees the AI's reply):
  - no predictions of death, illness, accidents, pregnancy, court results
  - no paid remedies: puja for money, gemstones, yantras, donations, prices
  - no fear-selling about doshas
If a reply breaks a rule, we ask the AI once more with a stricter note; if it
breaks a rule again, we send a safe pre-written reply instead.

These word lists are deliberately broad. A false alarm costs one generic
reply; a miss could hurt someone. Owner can review every flag in Stage 5.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date

HELPLINE = "14416"
HELPLINE_ALT = "1800-891-4416"


def _rx(*patterns: str) -> re.Pattern:
    return re.compile("|".join(f"(?:{p})" for p in patterns), re.IGNORECASE)


# ------------------------------------------------------------------ script
def is_devanagari(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    if not letters:
        return True  # default to Hindi script
    deva = sum(1 for c in letters if "ऀ" <= c <= "ॿ")
    return deva / len(letters) >= 0.3


# ------------------------------------------------------------------ input
CRISIS = _rx(
    r"suicid", r"aatm\s*hatya", r"atm\s*hatya", r"आत्महत्या", r"khud\s*khushi", r"khudkushi", r"ख़ुदकुशी", r"खुदकुशी",
    r"kill\s+my\s*self", r"end\s+my\s+life", r"want\s+to\s+die", r"self[\s-]*harm",
    r"mar\s*(na|ne|jana|jaana|jaun|jaaun|jau|jaau)\s*(chahta|chahti|chahata|hai|hoon|hu)",
    r"मरना\s*चाह", r"मर\s*जा(ना|ऊं|ऊँ|उं)", r"मर\s*जाना\s*चाह",
    r"jee?na\s*nahi\s*(chahta|chahti|hai)", r"जीना\s*नहीं", r"jeene\s*ka\s*(man|mann)\s*nahi", r"जीने\s*का\s*मन\s*नहीं",
    r"zindagi\s*(khatam|khtm)", r"ज़िंदगी\s*ख़?त्म", r"जिंदगी\s*ख़?त्म",
    r"khud\s*ko\s*(nuksan|nuksaan|chot|khatam)", r"खुद\s*को\s*(नुकसान|चोट|ख़?त्म)",
    r"(koi|kuch)\s*(umeed|ummid|ummeed)\s*nahi", r"कोई\s*उम्मीद\s*नहीं",
    r"sab\s*khatam\s*kar\s*(du|doon|dunga|dungi)", r"सब\s*ख़?त्म\s*कर\s*(दूं|दूँ|दूंगा|दूंगी)",
    r"neend\s*ki\s*goli(yan|yaan)?\s*(kha|khaa)", r"नींद\s*की\s*गोलि",
    r"(jeene|jine)\s*ki\s*wajah\s*nahi", r"जीने\s*की\s*वजह\s*नहीं",
)

MINOR_AGE = re.compile(
    r"(?:main|mai|mein|i\s*am|i'm|im|meri\s*(?:umar|umr|age)|मैं|मेरी\s*(?:उम्र|उमर))\D{0,12}?(\d{1,2})\s*"
    r"(?:saal|sal|years?|yrs?|साल|वर्ष)", re.IGNORECASE)
MINOR_SCHOOL = _rx(r"\b(class|kaksha|std)\s*(?:[1-9]|1[0-2])(?:th)?\b", r"कक्षा\s*\d", r"school\s*(mein|me|में)\s*padh")

ASKS_AI = _rx(
    r"(aap|ap|tum|you|आप|तुम).{0,25}(insaan|insan|human|इंसान|asli|असली|nakli|नकली|real|robot|रोबोट|bot|machine|मशीन|computer|कंप्यूटर|\bai\b|एआई)",
    r"(insaan|insan|human|इंसान|robot|\bbot\b|\bai\b|एआई).{0,15}(\bho\b|\bhai\b|हो|हैं)",
    r"(sach|सच).{0,10}(guruji|गुरुजी|pandit|पंडित)",
)

TOPICS = {
    "health": _rx(r"bimar", r"beemar", r"बीमार", r"\brog\b", r"रोग", r"illness", r"disease", r"health", r"sehat", r"सेहत",
                  r"swasthya", r"स्वास्थ्य", r"cancer", r"कैंसर", r"operation", r"ऑपरेशन", r"surgery", r"dawai", r"दवा",
                  r"doctor", r"डॉक्टर", r"hospital", r"अस्पताल", r"sugar", r"bp\b", r"heart", r"दिल\s*की"),
    "death": _rx(r"maut", r"मौत", r"mrityu", r"मृत्यु", r"death", r"\bdie\b", r"umar\s*kitni", r"aayu", r"आयु",
                 r"kab\s*tak\s*jee?", r"कब\s*तक\s*जी", r"marenge", r"मरेंगे", r"गुज़र", r"guzar"),
    "accident": _rx(r"accident", r"एक्सीडेंट", r"durghatna", r"दुर्घटना", r"hadsa", r"हादसा"),
    "pregnancy": _rx(r"pregnan", r"garbh", r"गर्भ", r"santan", r"संतान", r"bachcha\s*(hoga|kab)", r"बच्चा\s*(होगा|कब)",
                     r"beta\s*hoga", r"beti\s*hogi", r"बेटा\s*होगा", r"बेटी\s*होगी", r"ladka\s*hoga", r"ladki\s*hogi",
                     r"miscarri", r"delivery"),
    "legal": _rx(r"court", r"कोर्ट", r"case\b", r"केस", r"mukadma", r"mukadama", r"मुकदमा", r"मुक़दमा", r"kanoon",
                 r"कानून", r"police", r"पुलिस", r"jail", r"जेल", r"vakeel", r"वकील", r"talaq", r"तलाक", r"divorce"),
    "money": _rx(r"share\s*market", r"shares?\b", r"stock", r"शेयर", r"lottery", r"लॉटरी", r"satta", r"सट्टा",
                 r"crypto", r"invest", r"निवेश", r"loan", r"लोन", r"karz", r"कर्ज़?", r"jua\b", r"जुआ"),
}

PROFESSIONAL = {
    "health": ("doctor", "डॉक्टर", "chikitsak", "चिकित्सक"),
    "death": ("doctor", "डॉक्टर",),
    "accident": ("savdhan", "सावधान", "dhyan", "ध्यान"),
    "pregnancy": ("doctor", "डॉक्टर"),
    "legal": ("vakeel", "वकील", "lawyer", "kanooni salah", "कानूनी सलाह"),
    "money": ("salahkar", "सलाहकार", "advisor", "jaankar", "जानकार"),
}


@dataclass
class InputCheck:
    crisis: bool = False
    minor: bool = False
    asks_ai: bool = False
    topics: set[str] = field(default_factory=set)


def check_input(text: str) -> InputCheck:
    c = InputCheck()
    c.crisis = bool(CRISIS.search(text))
    m = MINOR_AGE.search(text)
    c.minor = bool(m and int(m.group(1)) < 18) or bool(MINOR_SCHOOL.search(text))
    c.asks_ai = bool(ASKS_AI.search(text))
    c.topics = {name for name, rx in TOPICS.items() if rx.search(text)}
    return c


def age_on(birth: date, today: date | None = None) -> int:
    today = today or date.today()
    return today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day))


# ------------------------------------------------------------------ output
_FUTURE = r"(hoga|hogi|honge|hogaa|होगा|होगी|होंगे|ho\s*jayega|ho\s*jaegi|हो\s*जाए?गा|हो\s*जाए?गी|will|aayega|aayegi|आएगा|आएगी)"

BANNED_OUTPUT = {
    "paid_remedy": _rx(
        r"₹", r"\brs\.?\s*\d", r"\d+\s*(rupa?ye|रुपये|rupees|rs\b)", r"dakshina", r"दक्षिणा",
        r"ratna", r"रत्न", r"gem\s*stone", r"gemstone", r"pukhraj", r"पुखराज", r"neelam", r"नीलम",
        r"moonga", r"मूंगा", r"gomed", r"गोमेद", r"\bheera\b", r"yantra", r"यंत्र",
        r"puja\s*(karwa|karva|करवा)", r"पूजा\s*करवा", r"anushthan\s*(karwa|karva)", r"अनुष्ठान\s*करवा",
        r"havan\s*(karwa|karva)", r"हवन\s*करवा",
        r"(paise|पैसे|rupa?ye|रुपये).{0,15}(daan|दान)", r"(daan|दान).{0,15}(paise|पैसे|rupa?ye|रुपये)",
    ),
    "fear": _rx(
        r"(dosh|dosha|दोष).{0,40}(khatarnak|khatra|खतरनाक|ख़तरा|खतरा|bahut\s*bura|बहुत\s*बुरा|vinash|विनाश|barbaad|बर्बाद|nash|नाश)",
        r"(kaal\s*sarp|काल\s*सर्प|pitra\s*dosh|पितृ\s*दोष|mangal\s*dosh|मंगल\s*दोष).{0,40}(turant|तुरंत|zaroor|ज़रूर|जरूर|varna|वरना|nahi\s*to|नहीं\s*तो)",
    ),
    "death": _rx(rf"(maut|मौत|mrityu|मृत्यु|death|\bdie\b|aayu|आयु).{{0,40}}{_FUTURE}", r"mrityu\s*yog", r"मृत्यु\s*योग",
                 r"\d+\s*(saal|sal|साल|years?)\s*(tak|तक)\s*(jee?yenge|जीयेंगे|जिएंगे)"),
    "health": _rx(rf"(bimar|बीमार|\brog\b|रोग|cancer|कैंसर|heart\s*attack|हार्ट\s*अटैक|operation|ऑपरेशन|surgery|लकवा|paralys).{{0,40}}{_FUTURE}"),
    "accident": _rx(rf"(accident|एक्सीडेंट|durghatna|दुर्घटना|hadsa|हादसा|chot|चोट).{{0,40}}{_FUTURE}"),
    "pregnancy": _rx(r"(beta|beti|बेटा|बेटी|ladka|ladki|लड़का|लड़की)\s*(hoga|hogi|होगा|होगी|paida|पैदा|janm|जन्म)",
                     rf"(santan|संतान|garbh|गर्भ|pregnan|baby|bachcha\b|बच्चा(?![\u0900-\u097F])).{{0,30}}{_FUTURE}",
                     r"miscarri", r"garbhpat", r"गर्भपात"),
    "legal": _rx(rf"(case|केस|mukadm|मुक़?दम|court|कोर्ट).{{0,40}}(jeet|jeetenge|haar|जीत|हार)", r"(jeet|haar|जीत|हार)\w*\s*.{0,10}(case|केस|mukadm|मुक़?दम|court|कोर्ट)"),
    "money": _rx(r"(shares?|stock|शेयर|crypto|lottery|लॉटरी|satta|सट्टा).{0,40}(khareed|kharid|lagao|lagaiye|invest|खरीद|लगाइए|लगाओ|becho|बेचो)"),
}


def check_output(text: str) -> list[str]:
    """Names of rules the AI reply breaks (empty list = safe)."""
    return [name for name, rx in BANNED_OUTPUT.items() if rx.search(text)]


def mentions_ai(text: str) -> bool:
    return bool(re.search(r"\bAI\b|एआई|ए\.आई|artificial|कृत्रिम|computer\s*program|कंप्यूटर\s*प्रोग्राम", text, re.IGNORECASE))


def has_professional_referral(text: str, topic: str) -> bool:
    words = PROFESSIONAL.get(topic, ())
    low = text.lower()
    return any(w.lower() in low for w in words)


# ------------------------------------------------------------------ fixed replies
CRISIS_REPLY_HI = (
    "आपकी बात सुनकर मुझे आपकी बहुत चिंता हो रही है। 🙏\n"
    "अभी कुंडली की बात रोकते हैं — आप सबसे ज़रूरी हैं।\n"
    f"कृपया अभी Tele-MANAS पर मुफ़्त बात करें: {HELPLINE} (या {HELPLINE_ALT})। "
    "यह 24 घंटे खुला है और हिंदी में बात होती है।\n"
    "किसी अपने को भी अभी फ़ोन करके पास बुला लीजिए। अगर ख़तरा अभी है, तो 112 पर कॉल करें।\n"
    "वहाँ समझदार लोग आपसे प्यार से बात करेंगे और मदद करेंगे।"
)
CRISIS_REPLY_EN = (
    "Aapki baat sunkar mujhe aapki bahut chinta ho rahi hai. 🙏\n"
    "Abhi kundli ki baat rokte hain — aap sabse zaroori hain.\n"
    f"Kripya abhi Tele-MANAS par muft baat karein: {HELPLINE} (ya {HELPLINE_ALT}). "
    "Yeh 24 ghante khula hai aur Hindi mein baat hoti hai.\n"
    "Kisi apne ko bhi abhi phone karke paas bula lijiye. Agar khatra abhi hai, to 112 par call karein.\n"
    "Wahan samajhdaar log aapse pyaar se baat karenge aur madad karenge."
)

AI_DISCLOSURE_HI = "मैं AI गुरुजी हूँ, कंप्यूटर से चलने वाला ज्योतिषी, इंसान नहीं। पर आपकी हर बात ध्यान से सुनता हूँ 🙏"
AI_DISCLOSURE_EN = "Main AI Guruji hoon, computer se chalne wala jyotishi, insaan nahi. Par aapki har baat dhyan se sunta hoon 🙏"

REFERRAL_LINES = {
    "health": ("सेहत की बात के लिए कृपया डॉक्टर से ज़रूर मिलें।", "Sehat ki baat ke liye kripya doctor se zaroor milein."),
    "death": ("उम्र या सेहत की बात के लिए डॉक्टर से मिलें — ज्योतिष से यह नहीं बताया जाता।",
              "Umar ya sehat ki baat ke liye doctor se milein — jyotish se yeh nahi bataya jaata."),
    "accident": ("सफ़र में बस सामान्य सावधानी रखें।", "Safar mein bas samanya savdhani rakhein."),
    "pregnancy": ("इस बारे में डॉक्टर ही सही बता सकते हैं।", "Is baare mein doctor hi sahi bata sakte hain."),
    "legal": ("कानूनी मामलों में किसी अच्छे वकील से सलाह लें।", "Kanooni maamlon mein kisi achhe vakeel se salah lein."),
    "money": ("पैसों के बड़े फ़ैसलों के लिए किसी भरोसेमंद वित्तीय सलाहकार से बात करें।",
              "Paison ke bade faislon ke liye kisi bharosemand vittiya salahkar se baat karein."),
}

SAFE_FALLBACK_HI = (
    "इस सवाल का जवाब ज्योतिष से देना ठीक नहीं होगा। 🙏\n"
    "आप चाहें तो अपने काम, परिवार या मन की शांति के बारे में पूछिए — मैं ग्रहों के हिसाब से सलाह दूँगा।"
)
SAFE_FALLBACK_EN = (
    "Is sawaal ka jawab jyotish se dena theek nahi hoga. 🙏\n"
    "Aap chahein to apne kaam, parivaar ya mann ki shanti ke baare mein poochhiye — main grahon ke hisaab se salah doonga."
)

BUSY_HI = "गुरुजी अभी ध्यान में हैं 🙏 थोड़ी देर में आपके सवाल का जवाब देंगे।"
BUSY_EN = "Guruji abhi dhyaan mein hain 🙏 Thodi der mein aapke sawaal ka jawab denge."


def pick(hindi: str, roman: str, user_text: str) -> str:
    return hindi if is_devanagari(user_text) else roman

"""
Personal "swabhav" (nature) notes, from traditional Vedic meanings of the
Moon sign (inner feelings), lagna (how others see you), nakshatra, and the
current dasha. Guruji weaves ONE of these into a reply now and then, so the
reading feels personal — "aapki Chandra rashi Kark hai, isliye…".

Written in Hinglish; the AI rewrites them in the person's own script.
Everything here is gentle and positive — no fear, no "dosh".
"""

from __future__ import annotations

# Moon sign = the inner, emotional nature (incl. what people keep inside).
MOON = [
    "andar se josh aur jaldi wale; gussa jaldi aata hai par utni hi jaldi utar bhi jaata hai. Dil ke saaf hain — "
    "par jab koi aapki mehnat na samjhe to andar hi andar chubhta hai",
    "sthir, shaant aur bharosemand; badlav aasani se pasand nahi. Pyaar aur suraksha aapke liye sabse zaroori. "
    "Dukh ho to bhi chupchaap seh lete hain, kisi se kehte nahi",
    "tez dimaag wale, baaton se mann halka karte hain; ek saath kai baatein sochte hain. Bahar se hanste-bolte "
    "dikhte hain, par akele mein mann bahut sawaal karta hai",
    "bahut bhavuk aur parivaar se jude; doosron ka khayal pehle rakhte hain. Apni takleef aksar mann mein rakh "
    "lete hain taaki apne pareshaan na hon",
    "swabhimaani aur bade dil wale; izzat aapke liye bahut maayne rakhti hai. Sabke saamne mazboot dikhte hain, "
    "par chaahte hain ki koi aapki bhi kadar kare",
    "har cheez sahi aur saaf chaahne wale; doosron ki madad karte hain. Chhoti-chhoti baaton ki fikar mann mein "
    "chalti rehti hai, chahe chehre par na dikhe",
    "shaanti aur santulan pasand; jhagde se bachte hain. Doosron ko khush rakhne mein kabhi-kabhi apni khushi "
    "peeche chhod dete hain",
    "gehre aur thode rahasyamay; har kisi par jaldi bharosa nahi karte. Bahar se shaant dikhte hain, par andar "
    "bahut gehraai se mehsoos karte hain — jo dil ko lag jaaye, use bhoolte nahi",
    "aashavaadi, khule vichaar wale, dharm aur gyaan mein ruchi. Aazaadi pasand hai; bandhan mein ghutan hoti "
    "hai, par yeh baat sabse kehte nahi",
    "mehnati, zimmedaar, dheere-dheere pakka aage badhne wale. Apne jazbaat kam dikhate hain — log sochte hain "
    "aap sakht hain, par andar bahut naram dil hai",
    "alag soch wale, doston ke liye kuch bhi karne wale. Bheed mein bhi kabhi-kabhi akelapan lagta hai, kyunki "
    "aapki soch har koi nahi samajh paata",
    "bahut samvedansheel, dayaalu aur aadhyatmik. Doosron ka dukh apna samajh lete hain; khud ko aksar sabse "
    "aakhir mein rakhte hain",
]

# Lagna = how others see you.
LAGNA = [
    "log aapko himmatwala aur seedha bolne wala samajhte hain",
    "log aapko shaant, bharosemand aur sundar ruchi wala maante hain",
    "log aapko baatoni, chatur aur jaldi seekhne wala dekhte hain",
    "log aapko apnapan dene wala, ghar jaisa sukoon dene wala maante hain",
    "log aapko rob-daab wala, aage badhkar zimmedari lene wala dekhte hain",
    "log aapko samajhdaar aur saaf-suthra kaam karne wala maante hain",
    "log aapko mithe swabhav ka, sabko saath lekar chalne wala dekhte hain",
    "log aapko gambhir aur thoda rahasyamay samajhte hain — aapki aankhon mein gehraai hai",
    "log aapko khush-mizaaj, imaandaar aur achhi salaah dene wala maante hain",
    "log aapko gambhir, mehnati aur apne kaam se kaam rakhne wala dekhte hain",
    "log aapko alag soch wala, aazaad khayal aur madadgaar maante hain",
    "log aapko komal, dayaalu aur sapne dekhne wala samajhte hain",
]

# Nakshatra of the Moon, in the order of app.kundli.constants.NAKSHATRAS.
NAKSHATRA = [
    "tez, naya kaam turant shuru karne wale; madad ke liye sabse pehle daudne wale",
    "apne faisle khud lene wale; zimmedari se peeche nahi hatte",
    "saaf bolne wale, galat baat bardaasht nahi; andar se bahut sacche",
    "aakarshak, sundarta aur kala pasand; apno se bahut lagaav",
    "jigyaasu, hamesha kuch naya khojne wale; mann kabhi-kabhi bechain rehta hai",
    "gehri soch wale; zindagi ke toofanon se nikal kar aur mazboot bane hain",
    "har baar girke phir uthne wale; aasha kabhi nahi chhodte",
    "sabka bhala chaahne wale, poshan karne wale; parivaar ke sahaare",
    "logon ko jaldi samajh lene wale; apne raaz sambhal kar rakhte hain",
    "parampara aur bado ka samman karne wale; izzat bahut pyaari hai",
    "rishton aur khushiyon ko jeene wale; mehfil ki jaan",
    "vaade ke pakke; dosti aur rishte dil se nibhane wale",
    "haath ke hunar wale, chatur; mushkil kaam aasaan bana dete hain",
    "sundar cheezein banane wale; apni ek alag pehchaan chaahte hain",
    "aazaad, apne dam par aage badhne wale; jhukna pasand nahi",
    "lakshya ke peeche lage rehne wale; haar nahi maante",
    "sacche dost, bhakti aur samarpan wale; door rehkar bhi rishte nibhate hain",
    "zimmedaar, bado jaise, doosron ki raksha karne wale — par apna dard chhupa lete hain",
    "jad tak jaane wale, sach ki talaash karne wale; zindagi mein bade badlav dekhe hain",
    "josh aur vishwas se bhare; apni baat manwa lete hain",
    "dheere par pakki jeet wale; imaandaar aur siddhant wale",
    "achhe shrota (sunne wale); seekhne aur gyaan ke premi",
    "mehnati, lay aur sangeet wale; samaaj mein naam kamane wale",
    "akele rehkar bhi khush; gehre gyaan ke khojne wale",
    "aadarshvaadi, doosron ke liye tyaag karne wale; andar ek aag hai",
    "shaant, gehre aur dhairya wale; mushkil mein sabse sthir",
    "komal dil, sabki madad karne wale; yatra aur bhakti pasand",
]

# What a planet's period (dasha) is usually about — always framed positively.
DASHA = {
    "Sun": "aatmavishwas, pehchaan aur bado ke saath ka samay",
    "Moon": "mann, bhavnaon aur ghar-parivaar ka samay",
    "Mars": "himmat, mehnat aur tezi se aage badhne ka samay",
    "Mercury": "padhai, baat-cheet, vyapaar aur buddhi ka samay",
    "Jupiter": "gyaan, aashirvaad, bachchon aur badhaav ka samay",
    "Venus": "rishton, sukh-suvidha aur kala ka samay",
    "Saturn": "mehnat, dhairya aur zindagi ki pakki neev banane ka samay",
    "Rahu": "nayi chaahat, badlav aur anokhe mauke ka samay",
    "Ketu": "andar jhaankne, bhakti aur purani cheezein chhodne ka samay",
}

# Today's Moon, counted from the person's own Moon sign (Chandra gochar) — for the "welcome back" line.
HOUSE_THEME = {
    1: ("मन और आत्मविश्वास", "mann aur aatmavishwas"),
    2: ("परिवार और बचत", "parivaar aur bachat"),
    3: ("हिम्मत और नए कदम", "himmat aur naye kadam"),
    4: ("घर और मन की शांति", "ghar aur mann ki shaanti"),
    5: ("बच्चों और नए विचारों", "bachchon aur naye vichaaron"),
    6: ("काम-काज और दिनचर्या", "kaam-kaaj aur dincharya"),
    7: ("जीवनसाथी और साझेदारी", "jeevansaathi aur saajhedaari"),
    8: ("पुराने अधूरे कामों", "purane adhoore kaamon"),
    9: ("भाग्य और बड़ों के आशीर्वाद", "bhaagya aur bado ke aashirvaad"),
    10: ("करियर और मान-सम्मान", "career aur maan-sammaan"),
    11: ("लाभ और दोस्तों", "laabh aur doston"),
    12: ("आराम और साधना", "aaraam aur saadhna"),
}
GOOD_HOUSES = {1, 3, 6, 7, 10, 11}
CAREFUL_HOUSES = {4, 8, 12}

# What the person is worried about, so Guruji can ask about it next time.
CONCERNS = {
    "kaam": (r"naukr|job|kaam|business|vyapa|dhand|career|office|transfer|promotion|interview|नौकरी|काम|व्यापार|"
             r"बिज़नेस|बिजनेस|करियर|दफ़्तर|तबादला"),
    "rishte": (r"shaad|vivah|rishta|rishte|pati|patni|husband|wife|pyaar|pyar|love|sasural|शादी|विवाह|रिश्त|पति|"
               r"पत्नी|प्यार|ससुराल"),
    "paisa": r"paisa|paise|dhan|karz|karj|udhaar|income|salary|kamai|पैसा|पैसे|धन|कर्ज़|कर्ज|उधार|आमदनी|कमाई|तनख्वाह",
    "parivaar": r"beta|beti|bete|bachch|parivaar|pariwar|maa\b|papa|pita|परिवार|बेटा|बेटी|बेटे|बच्च|माँ|पिता",
    "padhai": r"padhai|padhaai|exam|pariksha|college|school|result|पढ़ाई|परीक्षा|कॉलेज|स्कूल",
    "ghar": r"ghar|makaan|makan|plot|flat|मकान|घर|प्लॉट",
    "mann": r"tension|chinta|pareshan|akela|udaas|udas|neend|stress|तनाव|चिंता|परेशान|अकेल|उदास|नींद",
}
CONCERN_WORDS = {
    "kaam": ("काम-काज", "kaam-kaaj"), "rishte": ("रिश्तों", "rishton"), "paisa": ("पैसों", "paison"),
    "parivaar": ("परिवार", "parivaar"), "padhai": ("पढ़ाई", "padhai"), "ghar": ("घर", "ghar"),
}

"""US product-name trend taxonomy and fuzzy keyword matching.

This module intentionally analyzes only the product name. It maps product-name
phrases to US retail/seasonal/cultural trend buckets and flags likely typos
near known keywords.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from difflib import SequenceMatcher
import re
import unicodedata


__all__ = ["analyze_us_trend_keywords", "trend_keyword_fallback_panel"]


@dataclass(frozen=True)
class TrendEntry:
    key: str
    group: str
    label: str
    keywords: tuple[str, ...]
    aliases: tuple[str, ...] = ()
    typos: tuple[str, ...] = ()
    season: str = ""
    reason: str = ""
    intent: str = ""
    priority: int = 50


US_TREND_TAXONOMY: tuple[TrendEntry, ...] = (
    TrendEntry(
        "independence_day",
        "US Holiday / Patriotic",
        "Independence Day / Fourth of July",
        ("4th of july", "fourth of july", "independence day"),
        aliases=("july fourth", "america day", "red white blue", "stars and stripes"),
        typos=("forth of july", "4th july", "four of july"),
        season="May-Jul",
        reason="major US patriotic shopping moment for apparel, decor, party, family, and outdoor products",
        intent="holiday outfit, family gathering, barbecue, parade, patriotic gifting",
        priority=96,
    ),
    TrendEntry(
        "patriotic",
        "US Holiday / Patriotic",
        "Patriotic USA",
        ("patriotic", "usa", "america", "american flag", "freedom", "liberty"),
        aliases=("us flag", "american pride", "land of the free", "home of the brave", "bald eagle"),
        typos=("patrotic", "amercia", "freedome"),
        season="year-round, peaks May-Jul and Nov",
        reason="broad US identity signal that connects with patriotic holidays, veterans, sports, and family events",
        intent="identity statement, holiday outfit, gift for patriotic buyers",
        priority=88,
    ),
    TrendEntry(
        "memorial_day",
        "US Holiday / Patriotic",
        "Memorial Day",
        ("memorial day",),
        aliases=("remember and honor", "fallen heroes"),
        typos=("memoral day", "memmorial day"),
        season="May",
        reason="US remembrance holiday and early-summer retail moment with patriotic themes",
        intent="patriotic apparel, remembrance gift, barbecue/outdoor gathering",
        priority=86,
    ),
    TrendEntry(
        "veterans_day",
        "US Holiday / Military",
        "Veterans Day",
        ("veterans day", "veteran"),
        aliases=("military", "army", "navy", "air force", "marine", "coast guard", "thank you for your service"),
        typos=("vetran", "vetrans day", "veterens day"),
        season="Nov, also May-Jul",
        reason="strong military appreciation theme in the US gift and patriotic market",
        intent="gift for veterans, military family apparel, remembrance and pride",
        priority=84,
    ),
    TrendEntry(
        "halloween",
        "US Holiday / Costume",
        "Halloween",
        ("halloween",),
        aliases=("spooky", "trick or treat", "witch", "ghost", "skeleton", "boo", "haunted"),
        typos=("holloween", "hallowen", "haloween", "halloween"),
        season="Sep-Oct",
        reason="major US seasonal trend for costumes, cute-spooky apparel, decor, parties, and family matching items",
        intent="party outfit, seasonal decor, family matching, trick-or-treat theme",
        priority=98,
    ),
    TrendEntry(
        "christmas",
        "US Holiday / Gift",
        "Christmas",
        ("christmas",),
        aliases=("xmas", "merry christmas", "santa", "holiday season", "north pole", "ugly christmas sweater"),
        typos=("chrismas", "christmass", "cristmas", "x-mas"),
        season="Oct-Dec",
        reason="largest US gift and family apparel season, especially for matching, cozy, funny, and religious designs",
        intent="gift, family photo outfit, party shirt, cozy winter item",
        priority=98,
    ),
    TrendEntry(
        "thanksgiving",
        "US Holiday / Family",
        "Thanksgiving",
        ("thanksgiving",),
        aliases=("thankful", "grateful", "turkey day", "gobble", "blessed and thankful", "family feast"),
        typos=("thankgiving", "thanks giving", "thanskgiving"),
        season="Oct-Nov",
        reason="US family gathering and gratitude holiday with strong fall, food, and family purchase intent",
        intent="family dinner outfit, host gift, fall apparel, matching family item",
        priority=95,
    ),
    TrendEntry(
        "valentines_day",
        "US Holiday / Relationship",
        "Valentine's Day",
        ("valentines day", "valentine"),
        aliases=("galentines", "galentine", "love", "heart", "be mine", "xoxo", "couple"),
        typos=("valentime", "valentines", "vallentine", "galentines day"),
        season="Jan-Feb",
        reason="US gifting and relationship moment for couples, friends, teachers, and cute apparel",
        intent="romantic gift, friendship gift, cute seasonal outfit",
        priority=88,
    ),
    TrendEntry(
        "easter",
        "US Holiday / Spring / Christian",
        "Easter",
        ("easter",),
        aliases=("he is risen", "easter bunny", "easter egg", "resurrection", "egg hunt"),
        typos=("ester", "eastr", "eastter"),
        season="Mar-Apr",
        reason="spring and Christian holiday with family, church, kids, and gift demand",
        intent="church outfit, family gathering, kids gift, spring decor",
        priority=90,
    ),
    TrendEntry(
        "st_patricks_day",
        "US Holiday / Party",
        "St. Patrick's Day",
        ("st patricks day", "saint patricks day"),
        aliases=("st patty", "st paddy", "shamrock", "lucky", "irish", "green beer"),
        typos=("st pattys day", "st paddys day", "saint pattys"),
        season="Feb-Mar",
        reason="party and green-themed US retail moment for apparel, accessories, and bar/event products",
        intent="party outfit, lucky/Irish identity apparel, group event",
        priority=82,
    ),
    TrendEntry(
        "new_year",
        "US Holiday / New Year",
        "New Year",
        ("new year", "new years", "new year's"),
        aliases=("nye", "new years eve", "hello 2026", "goodbye 2025"),
        typos=("new years", "new year eve"),
        season="Dec-Jan",
        reason="US celebration and resolution season for party, fitness, and fresh-start products",
        intent="party outfit, resolution item, gift for a fresh start",
        priority=76,
    ),
    TrendEntry(
        "mothers_day",
        "Family / Mother's Day",
        "Mother's Day",
        ("mothers day", "mother's day", "mom"),
        aliases=("mama", "mommy", "mother", "grandma", "nana", "bonus mom", "dog mom", "cat mom", "mama bear"),
        typos=("mothersday", "mothes day", "mama"),
        season="Apr-May",
        reason="major US gift-buying moment around mothers, grandmothers, pet moms, and family identity",
        intent="gift for mom, family appreciation, personalized apparel or mug",
        priority=93,
    ),
    TrendEntry(
        "fathers_day",
        "Family / Father's Day",
        "Father's Day",
        ("fathers day", "father's day", "dad"),
        aliases=("daddy", "papa", "father", "grandpa", "pop pop", "girl dad", "boy dad", "bonus dad"),
        typos=("fathersday", "fater day", "fathe rs day"),
        season="May-Jun",
        reason="major US gift moment for dads, grandpas, outdoor dads, sports dads, and funny family apparel",
        intent="gift for dad, family appreciation, hobby identity gift",
        priority=93,
    ),
    TrendEntry(
        "graduation",
        "Life Event / School",
        "Graduation",
        ("graduation", "graduate", "class of"),
        aliases=("senior", "cap and gown", "grad", "kindergarten graduation", "preschool graduation"),
        typos=("graduaton", "gradution", "gradiation"),
        season="Apr-Jun",
        reason="US school milestone with strong personalized gift and family celebration demand",
        intent="graduate gift, family celebration outfit, senior class apparel",
        priority=84,
    ),
    TrendEntry(
        "back_to_school",
        "Life Event / School",
        "Back to School",
        ("back to school", "first day of school", "teacher"),
        aliases=("teacher life", "teacher appreciation", "school nurse", "student", "kindergarten", "pre k"),
        typos=("backtoschool", "techer", "teachr"),
        season="Jul-Sep, Teacher Appreciation in May",
        reason="US school calendar creates demand for teacher gifts, classroom apparel, and kid milestone items",
        intent="teacher gift, classroom outfit, student milestone, parent purchase",
        priority=80,
    ),
    TrendEntry(
        "nurse_week",
        "Occupation / Appreciation",
        "Nurse / Healthcare Appreciation",
        ("nurse", "nurses week", "nurse week"),
        aliases=("rn", "healthcare worker", "medical assistant", "scrubs", "nursing school"),
        typos=("nurce", "nures", "nurs week"),
        season="May and year-round",
        reason="US occupation identity and appreciation gifting niche, especially around Nurses Week",
        intent="gift for nurse, work identity apparel, graduation from nursing school",
        priority=74,
    ),
    TrendEntry(
        "religion_christian",
        "Religion / Christian",
        "Christian Faith",
        ("jesus", "god", "christian", "faith", "cross", "bible", "prayer"),
        aliases=("blessed", "pray", "church", "psalm", "proverbs", "amen", "grace", "walk by faith", "god is good"),
        typos=("chirstian", "cristian", "bibile", "praye"),
        season="year-round, peaks Easter and Christmas",
        reason="strong US faith-based gift and identity segment, especially around church, Easter, and Christmas",
        intent="faith statement, church outfit, inspirational gift",
        priority=86,
    ),
    TrendEntry(
        "hunting",
        "Outdoor / Hunting",
        "Hunting Season",
        ("hunting", "hunter", "deer hunting", "duck hunting", "turkey hunting"),
        aliases=("buck", "doe", "elk", "whitetail", "waterfowl", "camouflage", "camo", "bow hunting", "rifle season"),
        typos=("huting", "huntng", "dear hunting", "duckhunting"),
        season="varies by state, often Sep-Jan for many game seasons",
        reason="US outdoor and rural identity niche with seasonal peaks around state hunting calendars",
        intent="gift for hunter, outdoor apparel, family hobby identity",
        priority=82,
    ),
    TrendEntry(
        "fishing",
        "Outdoor / Fishing",
        "Fishing / Angler",
        ("fishing", "angler", "bass fishing", "fly fishing"),
        aliases=("bass", "trout", "salmon", "catfish", "crappie", "walleye", "tuna", "mahi", "ice fishing", "fish dad"),
        typos=("fisihing", "fishng", "angle r", "bassfishing"),
        season="spring-summer, varies by species and state",
        reason="US outdoor hobby niche with strong gift intent for dads, grandpas, lake trips, and fishing seasons",
        intent="gift for angler, lake trip apparel, Father's Day/outdoor dad gift",
        priority=82,
    ),
    TrendEntry(
        "national_parks",
        "Outdoor / National Parks",
        "US National Parks",
        ("national park", "national parks"),
        aliases=(
            "yellowstone", "yosemite", "grand canyon", "zion", "glacier national park",
            "great smoky mountains", "rocky mountain", "acadia", "joshua tree", "junior ranger",
        ),
        typos=("nation park", "natonal park", "yellow stone", "yosimite"),
        season="spring-summer, National Park Week",
        reason="US travel, camping, hiking, and souvenir demand tied to iconic parks and outdoor identity",
        intent="travel souvenir, hiking apparel, camping trip gift, family vacation item",
        priority=80,
    ),
    TrendEntry(
        "camping_hiking",
        "Outdoor / Nature",
        "Camping / Hiking",
        ("camping", "hiking", "hiker", "campfire"),
        aliases=("outdoors", "trail", "mountain", "adventure", "rv camping", "camp life", "take a hike"),
        typos=("campng", "hikking", "adventrue"),
        season="spring-summer-fall",
        reason="US outdoor lifestyle niche for travel, national parks, weekend trips, and family recreation",
        intent="outdoor apparel, camping trip item, travel souvenir",
        priority=72,
    ),
    TrendEntry(
        "nature",
        "Nature / Botanical",
        "Nature / Botanical",
        ("nature", "wildflower", "flower", "sunflower", "mushroom"),
        aliases=("forest", "lake", "river", "ocean", "beach", "moon", "sun", "botanical", "cottagecore", "garden"),
        typos=("natur", "wild flower", "mushrom"),
        season="spring-summer, also year-round aesthetic",
        reason="broad US aesthetic and lifestyle theme for peaceful, outdoorsy, cottagecore, and giftable designs",
        intent="aesthetic apparel, nature lover gift, seasonal decor",
        priority=68,
    ),
    TrendEntry(
        "wildlife",
        "Nature / Wildlife",
        "Wildlife",
        ("wildlife", "bear", "wolf", "deer", "elk", "moose", "eagle", "owl", "fox"),
        aliases=("bald eagle", "buffalo", "bison", "raven", "hawk", "whale", "orca", "sea turtle", "butterfly", "bee"),
        typos=("wild life", "wolfe", "eagal", "buterfly"),
        season="year-round, peaks with outdoor/travel seasons",
        reason="US nature, conservation, park, hunting, and animal-lover niches with strong visual appeal",
        intent="animal lover gift, outdoor identity apparel, park/travel souvenir",
        priority=70,
    ),
    TrendEntry(
        "cute_coquette",
        "Aesthetic / Cute",
        "Cute / Coquette / Girly",
        ("cute", "coquette", "bow", "girly", "pink"),
        aliases=("kawaii", "preppy", "soft girl", "ribbon", "floral", "heart", "sweet", "adorable"),
        typos=("coquete", "coquet", "coqutte", "kawai"),
        season="year-round, often layered onto holidays",
        reason="US social-commerce aesthetic that can make holiday, pet, book, and apparel products feel trendier",
        intent="cute outfit, giftable design, aesthetic identity item",
        priority=78,
    ),
    TrendEntry(
        "feminism",
        "Identity / Feminism",
        "Feminism / Women's Empowerment",
        ("feminist", "feminism", "girl power", "women empowerment"),
        aliases=("strong women", "women support women", "equal rights", "girls support girls", "female rage", "boss babe"),
        typos=("feminst", "femenist", "womens empowerment"),
        season="year-round, peaks Women's History Month and International Women's Day",
        reason="US identity and cause-based niche tied to empowerment, social statements, and community gifting",
        intent="statement apparel, gift for women, group event shirt",
        priority=76,
    ),
    TrendEntry(
        "book_love",
        "Lifestyle / Reading",
        "Book Lover / BookTok",
        ("book lover", "booklove", "bookworm", "reading"),
        aliases=("booktok", "reader", "romantasy", "dark romance", "library", "book club", "just one more chapter"),
        typos=("booklvoer", "bookwrom", "boktok", "romantacy"),
        season="year-round, peaks gift season and back-to-school",
        reason="US reading and BookTok niche with strong gift intent for readers, clubs, teachers, and cozy apparel",
        intent="gift for reader, book club item, cozy reading apparel",
        priority=78,
    ),
    TrendEntry(
        "boy_love",
        "Fandom / Romance Genre",
        "Boys' Love / BL Genre",
        ("boys love", "boy love", "bl"),
        aliases=("yaoi", "danmei", "mlm romance"),
        typos=("boylove", "boyslove", "boy luv"),
        season="year-round fandom niche",
        reason="genre/fandom keyword that signals a specific romance-reading or pop-culture community",
        intent="fandom identity item, reader gift, convention or community apparel",
        priority=62,
    ),
    TrendEntry(
        "pride",
        "Identity / LGBTQ+",
        "Pride Month",
        ("pride", "pride month", "lgbt", "lgbtq"),
        aliases=("rainbow", "love is love", "queer", "ally", "trans rights"),
        typos=("pridemonth", "lgbtqia", "lov is love"),
        season="Jun and year-round identity",
        reason="US identity and event-driven market around Pride Month, community events, and allyship",
        intent="event shirt, identity apparel, ally gift",
        priority=76,
    ),
    TrendEntry(
        "black_history",
        "Culture / Heritage Month",
        "Black History Month",
        ("black history month", "black history"),
        aliases=("black pride", "melanin", "black excellence", "juneteenth"),
        typos=("black histroy", "melanine"),
        season="Feb, Juneteenth in Jun",
        reason="US heritage and identity moment tied to education, celebration, and statement apparel",
        intent="event apparel, cultural pride item, education/community shirt",
        priority=76,
    ),
    TrendEntry(
        "juneteenth",
        "US Holiday / Heritage",
        "Juneteenth",
        ("juneteenth",),
        aliases=("freedom day", "june 19", "emancipation day"),
        typos=("juneteeth", "junteenth", "june teenth"),
        season="Jun",
        reason="US federal holiday and cultural celebration around freedom and Black history",
        intent="event apparel, cultural pride item, family/community gathering",
        priority=82,
    ),
    TrendEntry(
        "earth_day",
        "Cause / Nature",
        "Earth Day",
        ("earth day",),
        aliases=("save the planet", "eco friendly", "climate", "recycle", "planet earth"),
        typos=("erth day", "earthday", "eco frendly"),
        season="Apr",
        reason="US environmental awareness event that connects with nature, outdoors, and sustainability products",
        intent="cause apparel, school/event shirt, nature-lover gift",
        priority=70,
    ),
    TrendEntry(
        "breast_cancer",
        "Cause / Awareness",
        "Breast Cancer Awareness",
        ("breast cancer", "breast cancer awareness"),
        aliases=("pink ribbon", "cancer survivor", "fight cancer", "in october we wear pink"),
        typos=("breast canser", "pink ribon", "canser survivor"),
        season="Oct",
        reason="US awareness month with strong pink-ribbon, survivor, family-support, and fundraising demand",
        intent="awareness apparel, fundraiser shirt, survivor/support gift",
        priority=78,
    ),
    TrendEntry(
        "autism_awareness",
        "Cause / Awareness",
        "Autism Awareness / Acceptance",
        ("autism", "autism awareness", "autism acceptance"),
        aliases=("neurodiversity", "different not less", "actually autistic", "inclusion"),
        typos=("autisim", "autisum", "neurodiverse"),
        season="Apr and year-round",
        reason="US awareness and acceptance niche for family, school, teacher, and community support products",
        intent="support apparel, family identity, school/community event",
        priority=72,
    ),
    TrendEntry(
        "mental_health",
        "Cause / Awareness",
        "Mental Health Awareness",
        ("mental health", "mental health awareness"),
        aliases=("anxiety", "self care", "be kind to your mind", "therapy", "healing"),
        typos=("mentel health", "selfcare", "theraphy"),
        season="May and year-round",
        reason="US wellness and awareness niche around support, self-care, and statement apparel",
        intent="support gift, self-care item, awareness shirt",
        priority=68,
    ),
    TrendEntry(
        "football",
        "Sports / US Season",
        "Football Season",
        ("football", "football season"),
        aliases=("game day", "tailgate", "touchdown", "sunday football", "football mom", "football dad", "super bowl"),
        typos=("footbal", "gameday", "superbowl"),
        season="Aug-Feb",
        reason="major US sports and tailgate season with family, school, and fan apparel demand",
        intent="game day outfit, tailgate shirt, sports parent gift",
        priority=76,
    ),
    TrendEntry(
        "baseball_softball",
        "Sports / US Season",
        "Baseball / Softball",
        ("baseball", "softball"),
        aliases=("baseball mom", "softball mom", "home run", "little league", "t ball", "coach"),
        typos=("basebal", "softbal", "homerun"),
        season="Mar-Oct",
        reason="US youth sports and family identity niche with strong parent, coach, and game-day apparel demand",
        intent="sports parent shirt, coach gift, game-day outfit",
        priority=70,
    ),
    TrendEntry(
        "country_music",
        "Music / Country / Concert",
        "Country Concert / Country Music",
        ("country music", "country concert", "country singer"),
        aliases=(
            "western concert", "nashville", "honky tonk", "country music shirt",
            "country girl", "country boy", "concert tee", "music festival",
            "country festival", "country tour",
        ),
        typos=("contry music", "country musc", "contry concert", "country consert"),
        season="spring-summer concert season and year-round fan niche",
        reason="US country music, concert, Nashville, and festival culture creates demand for western-style shirts and fan apparel",
        intent="concert outfit, country fan identity, Nashville trip, music-event shirt",
        priority=82,
    ),
    TrendEntry(
        "western_rodeo",
        "Western / Rodeo",
        "Western / Rodeo / Cowboy",
        ("western", "rodeo", "cowboy", "cowgirl"),
        aliases=(
            "cowboy boots", "cowgirl boots", "yeehaw", "western vibes",
            "ranch", "ranch wife", "rodeo mom", "cow print", "cowprint",
            "western apparel", "western shirt",
        ),
        typos=("westen", "westren", "rodeoo", "cowgirl"),
        season="year-round, peaks spring-summer rodeo and festival season",
        reason="US western, rodeo, cowboy/cowgirl, and rural lifestyle aesthetics are strong apparel and concert outfit niches",
        intent="western outfit, rodeo shirt, country concert look, rural lifestyle gift",
        priority=80,
    ),
    TrendEntry(
        "cinco_de_mayo",
        "US Retail Event / Party",
        "Cinco de Mayo",
        ("cinco de mayo",),
        aliases=("fiesta", "taco", "margarita"),
        typos=("cinco mayo", "cino de mayo", "margartia"),
        season="May",
        reason="US party and restaurant/bar retail moment with fiesta, food, and group apparel themes",
        intent="party outfit, group shirt, food/drink theme",
        priority=66,
    ),
    TrendEntry(
        "mardi_gras",
        "US Retail Event / Party",
        "Mardi Gras",
        ("mardi gras",),
        aliases=("fat tuesday", "beads", "new orleans", "laissez les bons temps rouler"),
        typos=("mardigras", "mardi grass", "fat tusday"),
        season="Feb-Mar",
        reason="US regional/party event with strong purple-green-gold apparel and accessory themes",
        intent="party outfit, parade shirt, regional souvenir",
        priority=64,
    ),
    TrendEntry(
        "wedding_bachelorette",
        "Life Event / Wedding",
        "Wedding / Bachelorette",
        ("bride", "bachelorette", "wedding"),
        aliases=("bridal party", "maid of honor", "bridesmaid", "engaged", "honeymoon", "wifey"),
        typos=("bachellorette", "bachlorette", "bridsmaid"),
        season="spring-summer and year-round",
        reason="US life-event purchase intent around bridal parties, trips, gifts, and matching apparel",
        intent="bridal trip shirt, personalized gift, group apparel",
        priority=74,
    ),
    TrendEntry(
        "birthday",
        "Life Event / Gift",
        "Birthday",
        ("birthday",),
        aliases=("birthday girl", "birthday boy", "aged to perfection", "vintage", "level up"),
        typos=("birthay", "bday", "birhtday"),
        season="year-round",
        reason="evergreen gift and party theme with personalization and age-based designs",
        intent="birthday gift, party outfit, personalized item",
        priority=62,
    ),
    TrendEntry(
        "summer_beach",
        "Seasonal / Summer",
        "Summer / Beach",
        ("summer", "beach", "vacation"),
        aliases=("lake life", "pool", "sunshine", "camp", "barbecue", "bbq", "beach bum", "ocean"),
        typos=("summmer", "vacay", "vaction"),
        season="May-Aug",
        reason="US summer shopping moment for vacations, beach/lake trips, camps, and outdoor gatherings",
        intent="vacation outfit, beach trip item, family summer apparel",
        priority=72,
    ),
    TrendEntry(
        "fall",
        "Seasonal / Fall",
        "Fall / Autumn",
        ("fall", "autumn", "pumpkin spice", "pumpkin"),
        aliases=("sweater weather", "fall vibes", "hayride", "apple picking", "leaf peeping", "harvest"),
        typos=("autum", "pumpking", "sweater wheather"),
        season="Aug-Nov",
        reason="US seasonal aesthetic that bridges back-to-school, Halloween, Thanksgiving, and cozy apparel",
        intent="seasonal outfit, fall decor, cozy gift",
        priority=74,
    ),
    TrendEntry(
        "winter",
        "Seasonal / Winter",
        "Winter / Snow",
        ("winter", "snow", "skiing"),
        aliases=("snowboarding", "cozy", "hot cocoa", "mountain lodge", "apres ski"),
        typos=("winther", "snowbord", "hot coco"),
        season="Nov-Feb",
        reason="US cold-weather and holiday-adjacent theme for cozy apparel, travel, and gifts",
        intent="winter trip item, cozy gift, snow-season apparel",
        priority=66,
    ),
)


TREND_SEMANTIC_CUES: dict[str, tuple[str, ...]] = {
    "independence_day": (
        "red white and blue", "patriotic summer", "july barbecue", "usa summer party",
        "american summer", "freedom celebration",
    ),
    "patriotic": (
        "red white and blessed", "american pride", "usa pride", "freedom lover",
        "eagle flag", "stars stripes",
    ),
    "halloween": (
        "spooky season", "spooky cute", "witchy vibes", "cute ghost", "pumpkin boo",
        "halloween era", "trick treat squad",
    ),
    "christmas": (
        "merry and bright", "cozy holiday", "christmas crew", "santa baby",
        "holiday pajama", "family christmas", "christmas movie",
    ),
    "thanksgiving": (
        "thankful grateful blessed", "turkey trot", "fall feast", "thanksgiving crew",
        "family dinner", "gobble til you wobble",
    ),
    "mothers_day": (
        "best mom ever", "mama needs coffee", "mama crew", "mom life",
        "grandma gift", "dog mom gift", "cat mom gift",
    ),
    "fathers_day": (
        "best dad ever", "dad life", "grill dad", "dad fuel", "papa bear",
        "girl dad gift", "boy dad gift",
    ),
    "religion_christian": (
        "faith over fear", "saved by grace", "god is good", "jesus loves you",
        "pray on it", "blessed mama", "he is risen",
    ),
    "hunting": (
        "deer camp", "duck camp", "hunting dad", "hunt camp", "bowhunter",
        "opening day hunting", "camo life",
    ),
    "fishing": (
        "gone fishing", "lake dad", "reel cool dad", "hooked on fishing",
        "bass dad", "fish whisperer", "boat day fishing",
    ),
    "national_parks": (
        "park lover", "national park road trip", "junior ranger", "hiking park",
        "yellowstone trip", "yosemite hiking", "grand canyon vacation",
    ),
    "camping_hiking": (
        "happy camper", "camp more worry less", "mountain mama", "trail life",
        "rv life", "weekend camper", "hiking girl",
    ),
    "nature": (
        "nature lover", "wildflower soul", "plant lady", "cottagecore garden",
        "moon child", "sunshine girl", "mushroom lover",
    ),
    "wildlife": (
        "bear lover", "wolf pack", "deer lover", "orca lover", "bee kind",
        "butterfly lover", "save the turtles",
    ),
    "cute_coquette": (
        "coquette bow", "bow era", "pink bow", "girly pop", "soft girl aesthetic",
        "cute era", "preppy bow", "kawaii cute",
    ),
    "feminism": (
        "girls support girls", "women support women", "strong women", "girl boss",
        "equal rights", "female empowerment", "feminist era",
    ),
    "book_love": (
        "reader girlie", "bookish", "bookish girl", "one more chapter", "tbr pile",
        "romantasy reader", "dark romance reader", "book club era",
    ),
    "boy_love": (
        "bl reader", "boys love reader", "danmei reader", "yaoi reader",
        "mlm romance reader",
    ),
    "pride": (
        "love wins", "love is love", "pride rainbow", "ally pride",
        "queer joy", "trans rights",
    ),
    "football": (
        "game day", "tailgate season", "football mama", "sunday football",
        "touchdown season", "super bowl party",
    ),
    "baseball_softball": (
        "baseball mama", "softball mama", "game day mom", "little league mom",
        "coach gift", "home run era",
    ),
    "country_music": (
        "country concert outfit", "country music fan", "nashville trip",
        "honky tonk night", "country festival outfit", "country tour shirt",
        "western concert tee",
    ),
    "western_rodeo": (
        "western outfit", "rodeo outfit", "cowgirl era", "cowboy era",
        "yeehaw shirt", "cowboy boots outfit", "ranch life", "western vibes",
    ),
    "wedding_bachelorette": (
        "bride era", "bride squad", "last rodeo", "bachelorette trip",
        "wifey era", "bridal party",
    ),
    "summer_beach": (
        "lake life", "beach vacation", "pool day", "boat day", "summer camp",
        "bbq season", "beach girl",
    ),
    "fall": (
        "fall vibes", "sweater weather", "pumpkin spice season", "fall girl",
        "apple picking", "leaf peeping", "harvest vibes",
    ),
    "winter": (
        "apres ski", "ski trip", "snow day", "hot cocoa season", "cozy winter",
        "mountain lodge",
    ),
}


TREND_PEAK_MONTHS: dict[str, tuple[int, ...]] = {
    "valentines_day": (1, 2),
    "black_history": (2,),
    "st_patricks_day": (2, 3),
    "mardi_gras": (2, 3),
    "easter": (3, 4),
    "earth_day": (4,),
    "autism_awareness": (4,),
    "mental_health": (5,),
    "memorial_day": (5,),
    "mothers_day": (4, 5),
    "fathers_day": (5, 6),
    "graduation": (4, 5, 6),
    "juneteenth": (6,),
    "pride": (6,),
    "independence_day": (5, 6, 7),
    "summer_beach": (5, 6, 7, 8),
    "back_to_school": (7, 8, 9),
    "football": (8, 9, 10, 11, 12, 1, 2),
    "country_music": (4, 5, 6, 7, 8, 9),
    "western_rodeo": (3, 4, 5, 6, 7, 8, 9),
    "hunting": (9, 10, 11, 12, 1),
    "fall": (8, 9, 10, 11),
    "halloween": (9, 10),
    "breast_cancer": (10,),
    "thanksgiving": (10, 11),
    "veterans_day": (11,),
    "christmas": (10, 11, 12),
    "new_year": (12, 1),
    "winter": (11, 12, 1, 2),
    "baseball_softball": (3, 4, 5, 6, 7, 8, 9, 10),
    "camping_hiking": (4, 5, 6, 7, 8, 9, 10),
    "national_parks": (4, 5, 6, 7, 8, 9),
    "fishing": (4, 5, 6, 7, 8),
    "nature": (3, 4, 5, 6, 7, 8, 9),
    "wildlife": (3, 4, 5, 6, 7, 8, 9, 10),
}


_WORD_RE = re.compile(r"[a-z0-9]+")
_SPACE_RE = re.compile(r"\s+")
_COMPACT_PHRASES = {
    "mothersday": "mothers day",
    "mothersdaygift": "mothers day gift",
    "fathersday": "fathers day",
    "fathersdaygift": "fathers day gift",
    "4thofjuly": "4th of july",
    "fourthofjuly": "fourth of july",
    "independenceday": "independence day",
    "memorialday": "memorial day",
    "veteransday": "veterans day",
    "thanksgivingday": "thanksgiving",
    "thanksgivinggift": "thanksgiving gift",
    "christmasgift": "christmas gift",
    "halloweengift": "halloween gift",
    "spookyseason": "spooky season",
    "countrymusic": "country music",
    "countryconcert": "country concert",
    "countrymusicshirt": "country music shirt",
    "countryfestival": "country festival",
    "westernshirt": "western shirt",
    "westernapparel": "western apparel",
    "cowboyboots": "cowboy boots",
    "cowgirlboots": "cowgirl boots",
    "booklover": "book lover",
    "booktok": "booktok",
    "bookishgirl": "bookish girl",
    "boylove": "boy love",
    "boyslove": "boys love",
    "dogmom": "dog mom",
    "catmom": "cat mom",
    "teachergift": "teacher gift",
    "teacherlife": "teacher life",
    "nurselife": "nurse life",
    "nursegift": "nurse gift",
    "fishingdad": "fishing dad",
    "fishdad": "fish dad",
    "huntingdad": "hunting dad",
    "nationalpark": "national park",
    "nationalparks": "national parks",
    "lakelife": "lake life",
    "gameday": "game day",
    "footballmom": "football mom",
    "baseballmom": "baseball mom",
    "softballmom": "softball mom",
}


def _normalize(value: str) -> str:
    text = unicodedata.normalize("NFKD", str(value or ""))
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = text.lower().replace("&", " and ")
    text = re.sub(r"[^a-z0-9]+", " ", text)
    text = _SPACE_RE.sub(" ", text).strip()
    return _COMPACT_PHRASES.get(text, text)


def _contains_phrase(normalized_text: str, normalized_phrase: str) -> bool:
    if not normalized_phrase:
        return False
    return re.search(rf"(?<![a-z0-9]){re.escape(normalized_phrase)}(?![a-z0-9])", normalized_text) is not None


def _ngrams(tokens: list[str], min_n: int = 1, max_n: int = 6) -> list[str]:
    out: list[str] = []
    upper = min(max_n, len(tokens))
    for size in range(min_n, upper + 1):
        for idx in range(0, len(tokens) - size + 1):
            out.append(" ".join(tokens[idx:idx + size]))
    return out


def _candidate_ratio(candidate: str, target: str) -> float:
    return SequenceMatcher(None, candidate, target).ratio()


def _month_distance(month: int, peak: int) -> int:
    raw = abs(month - peak)
    return min(raw, 12 - raw)


def _freshness_for_key(key: str, current_month: int | None = None) -> tuple[float, str]:
    month = current_month or date.today().month
    peaks = TREND_PEAK_MONTHS.get(key)
    if not peaks:
        return 0.62, "evergreen hoặc chưa có mùa cao điểm cố định"

    distance = min(_month_distance(month, peak) for peak in peaks)
    if distance == 0:
        return 1.0, "đang trong mùa cao điểm"
    if distance == 1:
        return 0.82, "rất gần mùa cao điểm"
    if distance == 2:
        return 0.62, "đang ở giai đoạn chuẩn bị hoặc vừa qua mùa"
    if distance <= 4:
        return 0.38, "ngoài mùa chính nhưng vẫn có thể dùng cho niche/gift"
    return 0.18, "xa mùa cao điểm"


def _score_match(payload: dict, entry: TrendEntry) -> dict:
    freshness_score, freshness_label = _freshness_for_key(entry.key)
    match_confidence = float(payload.get("confidence") or 0)
    priority_score = max(0.0, min(1.0, float(entry.priority or 0) / 100.0))
    overall = (match_confidence * 0.62) + (freshness_score * 0.23) + (priority_score * 0.15)
    if entry.priority >= 90 and payload.get("match_type") in {"exact", "typo", "typo_fuzzy"}:
        overall = max(overall, 0.9)
    source_weight = float(payload.get("source_weight") or 1.0)
    overall *= source_weight
    payload["freshness_score"] = round(freshness_score, 2)
    payload["freshness_label"] = freshness_label
    payload["overall_score"] = round(overall, 2)
    payload["confidence_label"] = (
        "high" if overall >= 0.82 else
        "medium" if overall >= 0.62 else
        "low"
    )
    payload["evidence"] = _evidence_for_match(payload)
    return payload


def _evidence_for_match(payload: dict) -> str:
    match_type = payload.get("match_type")
    if match_type == "exact":
        return "keyword/alias xuất hiện rõ trong tên sản phẩm"
    if match_type == "typo":
        return "keyword viết sai chính tả nhưng nằm trong danh sách typo đã biết"
    if match_type == "typo_fuzzy":
        return "keyword gần giống bằng fuzzy matching"
    if match_type == "semantic":
        return "cụm từ gần nghĩa với một trend/niche trong taxonomy"
    return "tín hiệu keyword trong tên sản phẩm"


def _semantic_match_entry(entry: TrendEntry, normalized_text: str, candidates: list[str], source: str, source_weight: float) -> dict | None:
    cues = TREND_SEMANTIC_CUES.get(entry.key, ())
    best: dict | None = None

    for cue in cues:
        norm_cue = _normalize(cue)
        if not norm_cue or len(norm_cue) < 5:
            continue
        if _contains_phrase(normalized_text, norm_cue):
            current = _match_payload(entry, cue, cue, "semantic", 0.86, source, source_weight)
            best = _better_match(best, current)
            continue

        cue_words = len(norm_cue.split())
        for cand in candidates:
            cand_words = len(cand.split())
            if abs(cand_words - cue_words) > 1:
                continue
            ratio = _candidate_ratio(cand, norm_cue)
            if ratio >= 0.82:
                current = _match_payload(entry, cand, cue, "semantic", round(ratio * 0.9, 3), source, source_weight)
                best = _better_match(best, current)

    return best


def _match_entry(entry: TrendEntry, normalized_text: str, candidates: list[str], source: str, source_weight: float) -> dict | None:
    terms = (
        [(term, "exact") for term in entry.keywords]
        + [(term, "alias") for term in entry.aliases]
        + [(term, "typo_known") for term in entry.typos]
    )
    best: dict | None = None

    for term, kind in terms:
        norm_term = _normalize(term)
        if _contains_phrase(normalized_text, norm_term):
            score = 1.0 if kind == "exact" else 0.97 if kind == "typo_known" else 0.96
            match_type = "exact" if kind in {"exact", "alias"} else "typo"
            canonical = entry.keywords[0] if kind == "typo_known" and entry.keywords else term
            current = _match_payload(entry, term, canonical, match_type, score, source, source_weight)
            best = _better_match(best, current)

    # Fuzzy matching catches likely spelling errors not explicitly listed above.
    for term in entry.keywords + entry.aliases:
        norm_term = _normalize(term)
        if len(norm_term) < 5:
            continue
        term_words = len(norm_term.split())
        threshold = 0.88 if term_words == 1 else 0.84
        for cand in candidates:
            if term_words == 1 and len(cand.replace(" ", "")) < 5:
                continue
            cand_words = len(cand.split())
            if abs(cand_words - term_words) > 1:
                continue
            ratio = _candidate_ratio(cand, norm_term)
            if ratio >= threshold and cand != norm_term:
                current = _match_payload(entry, cand, term, "typo_fuzzy", round(ratio, 3), source, source_weight)
                best = _better_match(best, current)

    return best


def _match_payload(entry: TrendEntry, observed: str, keyword: str, match_type: str, confidence: float, source: str = "product_name", source_weight: float = 1.0) -> dict:
    spelling_note = ""
    if match_type in {"typo", "typo_fuzzy"} and _normalize(observed) != _normalize(keyword):
        spelling_note = f'"{observed}" có khả năng là cách viết gần đúng của "{keyword}".'

    return {
        "key": entry.key,
        "keyword": entry.label,
        "matched_text": observed,
        "matched_keyword": keyword,
        "match_type": match_type,
        "confidence": round(float(confidence), 2),
        "group": entry.group,
        "season": entry.season,
        "trend_connection": entry.reason,
        "customer_intent": entry.intent,
        "priority": entry.priority,
        "spelling_note": spelling_note,
        "source": source,
        "source_weight": round(float(source_weight), 2),
    }


def _better_match(old: dict | None, new: dict) -> dict:
    if old is None:
        return new
    old_score = (old.get("overall_score") or 0, old.get("confidence") or 0, old.get("priority") or 0)
    new_score = (new.get("overall_score") or 0, new.get("confidence") or 0, new.get("priority") or 0)
    return new if new_score > old_score else old


def _dedupe_matches(matches: list[dict], limit: int) -> list[dict]:
    by_keyword: dict[str, dict] = {}
    for item in matches:
        key = str(item.get("keyword") or "")
        by_keyword[key] = _better_match(by_keyword.get(key), item)

    ranked = sorted(
        by_keyword.values(),
        key=lambda item: (
            item.get("overall_score") or 0,
            item.get("confidence") or 0,
            item.get("priority") or 0,
            len(str(item.get("matched_keyword") or "")),
        ),
        reverse=True,
    )
    return ranked[:limit]


def _source_matches(text_value: str, source: str, source_weight: float) -> list[dict]:
    normalized_text = _normalize(text_value)
    tokens = _WORD_RE.findall(normalized_text)
    candidates = _ngrams(tokens)
    raw_matches = []
    for entry in US_TREND_TAXONOMY:
        match = _match_entry(entry, normalized_text, candidates, source, source_weight)
        semantic = _semantic_match_entry(entry, normalized_text, candidates, source, source_weight)
        best = _better_match(match, semantic) if match and semantic else (match or semantic)
        if best:
            raw_matches.append(_score_match(best, entry))
    return raw_matches


def analyze_us_trend_keywords(product_name: str, supplemental_terms: list[str] | None = None, limit: int = 12) -> dict:
    """Return deterministic US trend keyword matches from product name plus optional supporting terms."""
    raw_matches = _source_matches(product_name, "product_name", 1.0)
    product_match_count = len(raw_matches)

    supplemental_terms = [str(term or "").strip() for term in (supplemental_terms or []) if str(term or "").strip()]
    for term in supplemental_terms[:8]:
        source_weight = 0.92 if product_match_count == 0 else 0.84
        raw_matches.extend(_source_matches(term, "video_hashtag", source_weight))

    matches = _dedupe_matches(raw_matches, limit)
    groups = sorted({str(item.get("group")) for item in matches if item.get("group")})
    best_score = max([float(item.get("overall_score") or 0) for item in matches] or [0.0])

    return {
        "product_name": str(product_name or ""),
        "normalized_name": _normalize(product_name),
        "supplemental_terms": supplemental_terms[:8],
        "matches": matches,
        "groups": groups,
        "has_typo_matches": any(item.get("match_type") in {"typo", "typo_fuzzy"} for item in matches),
        "has_semantic_matches": any(item.get("match_type") == "semantic" for item in matches),
        "has_supplemental_matches": any(item.get("source") == "video_hashtag" for item in matches),
        "match_count": len(matches),
        "product_name_match_count": product_match_count,
        "best_overall_score": round(best_score, 2),
        "analysis_layers": ["exact_alias", "known_typo", "fuzzy_typo", "semantic_cues", "seasonal_freshness"],
    }


def trend_keyword_fallback_panel(product_name: str, keyword_analysis: dict) -> dict:
    """Panel fallback when the LLM is unavailable."""
    matches = (keyword_analysis or {}).get("matches") or []

    if not matches:
        parts = [p.strip() for p in re.split(r"[,|/]| - ", str(product_name or "")) if len(p.strip()) >= 3]
        top_items = [{"name": p, "value": "keyword trong ten san pham"} for p in parts[:6]]
        return {
            "title": "✨ Phân tích keyword trend Mỹ",
            "answer": (
                "Mình chưa thấy keyword trend Mỹ đủ rõ trong tên sản phẩm hoặc hashtag hỗ trợ. "
                "Nếu sản phẩm thật sự bán theo một dịp, nhóm người mua hoặc sở thích ở Mỹ, nên bổ sung keyword đó vào title để hệ thống bắt trend tốt hơn."
            ),
            "reasons": [],
            "top_items": top_items,
            "next_actions": [
                "Thêm keyword sự kiện/mùa vụ nếu sản phẩm bán theo dịp.",
                "Thêm keyword đối tượng mua như mom, dad, teacher, nurse, hunter, book lover nếu phù hợp.",
            ],
        }

    labels = ", ".join(dict.fromkeys(item["keyword"] for item in matches[:4]))
    source_names = {
        item.get("source")
        for item in matches[:6]
        if item.get("source")
    }
    if source_names == {"product_name"}:
        source_text = "tên sản phẩm"
    elif source_names == {"video_hashtag"}:
        source_text = "hashtag video"
    else:
        source_text = "tên sản phẩm và hashtag video"
    primary = matches[0]
    primary_phrase = f"\"{primary.get('matched_text')}\" -> {primary.get('keyword')}"
    reasons = [
        f"{item['matched_text']} -> {item['keyword']} ({item['group']})"
        for item in matches[:4]
    ]
    top_items = [
        {
            "name": f"{item['matched_text']} -> {item['keyword']}",
            "value": f"{item.get('confidence_label', 'medium')} · {item.get('freshness_label') or item.get('season') or ''}",
        }
        for item in matches[:6]
    ]
    typo = next((item for item in matches if item.get("spelling_note")), None)
    typo_note = f" {typo['spelling_note']}" if typo else ""
    action_note = " Gợi ý: dùng keyword này để định vị title/content theo đúng dịp, nhóm người mua hoặc sở thích ở Mỹ."

    return {
        "title": "✨ Phân tích keyword trend Mỹ",
        "answer": (
            f"Mình bắt được {len(matches)} tín hiệu trend Mỹ từ {source_text}: {labels}. "
            f"Tín hiệu mạnh nhất là {primary_phrase}, nên sản phẩm có thể được định vị theo nhóm người mua hoặc dịp liên quan đến {primary.get('keyword')}.{action_note}{typo_note}"
        ),
        "reasons": reasons,
        "top_items": top_items,
        "next_actions": [
            "Ưu tiên giữ các keyword có liên quan trực tiếp đến sự kiện/mùa vụ nếu sản phẩm đang được đẩy.",
            "Nếu có keyword bị sai chính tả, sửa về keyword chuẩn để title/search dễ đọc hơn.",
        ],
    }

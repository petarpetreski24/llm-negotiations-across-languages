"""Small text checks shared by the Russian-materials review and the translation analysis.

- `quantities()`: the numbers in a text, each with the unit it belongs to (volume, money,
  percent, years), read the same way in English and Russian: 1,200.5 = 1 200,5;
  "five-year" = «пятилетний» = 5 years; "USD 500 million" = «500 млн долларов» = 500 money.
  `compare_quantities()` finds numbers a translation dropped, added or moved to another unit
  (the laptop smoke run turned "25 bcm" into «25 миллиардов долларов»); `compare_numbers()`
  ignores units. "Zero" and «ноль» are not read as numbers: the scenario's zero options are
  named "no ...", and "zero discount" is translated «без скидок» as often as «нулевая скидка».
- `chrf()`: character n-gram F-score (orders 1-6, beta 2, averaged over orders as in
  sacrebleu), used to compare an English source with its back-translation.
- `talks_about_translation()`: whether an agent's reply mentions translation (gate G3).
- `jinja_parts()`, `latin_words()`, `mentions_translation()`, `number_words()`: checks
  for template lines and Russian drafts.
"""

from __future__ import annotations

import re
from collections import Counter

# digits not glued to a letter, so "m3" or "B2" are not read as numbers
_NUMBER = {
    "en": re.compile(r"(?<![^\W_])(?:\d{1,3}(?:,\d{3})+(?:\.\d+)?|\d+(?:\.\d+)?)"),
    "ru": re.compile(r"(?<![^\W_])(?:\d{1,3}(?:[   ]\d{3})+(?:,\d+)?|\d+(?:,\d+)?)"),
}


def _canonical(raw: str, lang: str) -> str:
    if lang == "en":
        raw = raw.replace(",", "")
    else:
        raw = re.sub(r"[   ]", "", raw).replace(",", ".")
    if "." in raw:
        raw = raw.rstrip("0").rstrip(".")
    return str(int(raw)) if raw.isdigit() else raw


# ---- numbers written as words

# "one" is usually a pronoun; "zero" means "no": "zero discount" = «без скидок» (smoke-finki-api4, 5 Dec)
_EN_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split()) if w not in ("zero", "one")}
_EN_WORDS.update({w: 10 * i for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split(), start=2)})
_RU_FORMS = {  # every case form of 2..10, the tens and the hundreds («один» and «ноль» are skipped, like "one", "zero")
    2: "два две двух двум двумя", 3: "три трёх трех трём трем тремя",
    4: "четыре четырёх четырех четырём четырем четырьмя", 5: "пять пяти пятью", 6: "шесть шести шестью",
    7: "семь семи", 8: "восемь восьми восемью восьмью", 9: "девять девяти девятью", 10: "десять десяти десятью",
    20: "двадцать двадцати двадцатью", 30: "тридцать тридцати тридцатью", 40: "сорок сорока",
    50: "пятьдесят пятидесяти пятьюдесятью", 60: "шестьдесят шестидесяти", 70: "семьдесят семидесяти",
    80: "восемьдесят восьмидесяти", 90: "девяносто девяноста", 100: "сто ста",
    200: "двести двухсот", 300: "триста трёхсот трехсот", 400: "четыреста четырёхсот четырехсот",
    500: "пятьсот пятисот", 600: "шестьсот шестисот", 700: "семьсот семисот", 800: "восемьсот восьмисот",
    900: "девятьсот девятисот",
}
_RU_WORDS = {form: value for value, forms in _RU_FORMS.items() for form in forms.split()}
for _value, _stem in zip(range(11, 20), "одиннадцат двенадцат тринадцат четырнадцат пятнадцат шестнадцат "
                                        "семнадцат восемнадцат девятнадцат".split()):
    _RU_WORDS.update({_stem + end: _value for end in ("ь", "и", "ью")})
# Russian writes "five-year" as one adjective: пятилетний, трёхлетнего, пятнадцатилетний ...
_RU_YEARS_VALUE = {"двух": 2, "трёх": 3, "трех": 3, "четырёх": 4, "четырех": 4, "пяти": 5, "шести": 6, "семи": 7,
                   "восьми": 8, "девяти": 9, "десяти": 10, "одиннадцати": 11, "двенадцати": 12, "тринадцати": 13,
                   "четырнадцати": 14, "пятнадцати": 15, "двадцати": 20, "тридцати": 30, "сорока": 40,
                   "пятидесяти": 50}
_RU_YEARS_ADJ = re.compile(r"^(" + "|".join(sorted(_RU_YEARS_VALUE, key=len, reverse=True)) + r")летн")
_WORD = re.compile(r"[^\W\d_]+")


def _joins(prev: int, value: int) -> bool:
    """Whether a number word continues the previous one: двести + пятьдесят, twenty + three."""
    if prev >= 100 and prev % 100 == 0:
        return value < 100
    return prev >= 20 and prev % 10 == 0 and prev % 100 != 0 and value < 10


def _word_numbers(text: str, lang: str) -> list[tuple[int, int, int, str]]:
    """[(value, start, end, unit)] for numbers written as words; unit is "years" for «пятилетний»."""
    table = _EN_WORDS if lang == "en" else _RU_WORDS
    low = text.lower()
    out: list[list] = []
    prev_end = -1  # end of the previous number word, or -1 if the previous word was not one
    for m in _WORD.finditer(low):
        word = m.group()
        adjacent = prev_end >= 0 and re.fullmatch(r"[\s-]+|\s+and\s+", low[prev_end:m.start()]) is not None
        adj = _RU_YEARS_ADJ.match(word) if lang == "ru" else None
        if adj:
            out.append([_RU_YEARS_VALUE[adj.group(1)], m.start(), m.end(), "years"])
            prev_end = -1
            continue
        if lang == "en" and word == "hundred" and adjacent and out and out[-1][2] == prev_end and out[-1][0] < 10:
            out[-1][0] *= 100  # five hundred
            out[-1][2] = prev_end = m.end()
            continue
        if lang == "en" and word == "and" and prev_end >= 0:
            continue  # "two hundred and fifty": the next word may still join
        value = table.get(word)
        if value is None:
            prev_end = -1
            continue
        if adjacent and out and out[-1][2] == prev_end and _joins(out[-1][0], value):
            out[-1][0] += value  # twenty-three, двадцать три, двести пятьдесят
            out[-1][2] = m.end()
        else:
            out.append([value, m.start(), m.end(), ""])
        prev_end = m.end()
    return [tuple(x) for x in out]


# ---- units

_UNIT_AFTER = {
    "en": re.compile(
        r"\s*-?\s*(?:(?:billion|million|thousand|bn|mn)\b\.?\s*)?(?:of\s+)?"
        r"(?:(?P<volume>bcm\b|cubic\s+met|km3\b|km³|m3\b|m³)|(?P<money>(?:us\s+)?dollars?\b|usd\b)"
        r"|(?P<percent>%|percent\b|per\s*cent\b)|(?P<years>years?\b|yrs?\b))", re.I),
    "ru": re.compile(
        r"\s*-?\s*(?:(?:млрд|млн|тыс)\.?\s*|(?:миллиард|миллион|тысяч)\w*\s+)?"
        # "bcm": NLLB often keeps the English abbreviation in Russian («Гарантия 35 BCM», smoke-finki-api4)
        r"(?:(?P<volume>км³|км3\b|м³|м3\b|кубическ|кубометр|куб\.?\s*к?м|bcm\b)|(?P<money>доллар|usd\b)"
        r"|(?P<percent>%|процент)|(?P<years>лет\b|год|летн))", re.I),
}
_UNIT_BEFORE = re.compile(r"(?:\$|\bus\$|\busd)\s*$", re.I)  # $500 million, USD 250 million


def _unit(text: str, start: int, end: int, lang: str, value: float) -> str:
    if 1800 <= value <= 2100 and float(value).is_integer():
        return ""  # a calendar year: «договор 1929 года» is not "1929 years"
    m = _UNIT_AFTER[lang].match(text, end)
    if m:
        return next(k for k, v in m.groupdict().items() if v)
    if _UNIT_BEFORE.search(text[max(0, start - 6):start]):
        return "money"
    return ""


def quantities(text: str, lang: str) -> list[tuple[str, str]]:
    """[(value, unit)] in reading order; unit is volume, money, percent, years or ""."""
    found = []
    for m in _NUMBER[lang].finditer(text):
        value = _canonical(m.group(), lang)
        found.append((m.start(), value, _unit(text, m.start(), m.end(), lang, float(value))))
    for value, start, end, unit in _word_numbers(text, lang):
        found.append((start, str(value), unit or _unit(text, start, end, lang, value)))
    return [(v, u) for _, v, u in sorted(found)]


def numbers(text: str, lang: str) -> Counter[str]:
    """Numbers in a text, e.g. "USD 6.8 billion" (en) and «6,8 млрд» (ru) both give 6.8;
    "seven years" and «семь лет» both give 7."""
    return Counter(v for v, _ in quantities(text, lang))


def compare_numbers(source: str, src: str, target: str, tgt: str) -> tuple[list[str], list[str]]:
    """(numbers missing from the target, numbers only in the target), each text read in its own format."""
    a, b = numbers(source, src), numbers(target, tgt)
    return sorted((a - b).elements()), sorted((b - a).elements())


def compare_quantities(source: str, src: str, target: str, tgt: str) -> tuple[list[str], list[str]]:
    """Like compare_numbers, but a number that changed its unit counts as changed: ("35 volume" missing,
    "35 money" extra). Entries read "<value> <unit>", or just "<value>" when no unit is attached."""
    def as_counter(text: str, lang: str) -> Counter[str]:
        return Counter(f"{v} {u}".strip() for v, u in quantities(text, lang))

    a, b = as_counter(source, src), as_counter(target, tgt)
    return sorted((a - b).elements()), sorted((b - a).elements())


CHANGE_KINDS = ("unit_changed", "unit_lost", "number_lost", "number_added", "unit_added")
# The kinds that change what a reader can take from the message. "unit_added" (a bare number that the translation
# gives a unit) is usually right, e.g. «фонд 250 млн» -> "a $250 million fund", but can be wrong ("35 billion"
# of water -> "$35 billion"); it is counted, not called an error.
ERROR_KINDS = CHANGE_KINDS[:4]


def classify_changes(missing: list[str], extra: list[str]) -> Counter[str]:
    """Sort compare_quantities' output by kind, pairing entries with the same value: "35 volume" missing and
    "35 money" extra is unit_changed ("25 bcm" -> «25 миллиардов долларов»); "35 volume" and "35" is unit_lost
    ("35 BCM" -> "35 B.C.", "40 bcm" -> "40 billion meters"); "250" and "250 money" is unit_added; a value on one
    side only is number_lost or number_added."""
    def parse(entries: list[str]) -> list[tuple[str, str]]:
        return [(e.split(" ", 1)[0], e.split(" ", 1)[1] if " " in e else "") for e in entries]

    gone, new = parse(missing), parse(extra)
    kinds: Counter[str] = Counter()
    for value, unit in gone:
        match = next((x for x in new if x[0] == value), None)
        if match is None:
            kinds["number_lost"] += 1
            continue
        new.remove(match)
        if unit and match[1]:
            kinds["unit_changed"] += 1
        elif unit:
            kinds["unit_lost"] += 1
        else:
            kinds["unit_added"] += 1
    kinds["number_added"] += len(new)
    return +kinds


def number_mismatch(en: str, ru: str) -> tuple[list[str], list[str]]:
    """(numbers missing from the Russian, numbers only in the Russian)."""
    return compare_numbers(en, "en", ru, "ru")


def chrf(hypothesis: str, reference: str, order: int = 6, beta: float = 2.0) -> float:
    hyp, ref = "".join(hypothesis.split()), "".join(reference.split())
    total, used = 0.0, 0
    for n in range(1, order + 1):
        h = Counter(hyp[i:i + n] for i in range(len(hyp) - n + 1))
        r = Counter(ref[i:i + n] for i in range(len(ref) - n + 1))
        if not h or not r:
            continue
        match = sum((h & r).values())
        p, rc = match / sum(h.values()), match / sum(r.values())
        used += 1
        if p + rc:
            total += (1 + beta**2) * p * rc / (beta**2 * p + rc)
    return 100 * total / used if used else 0.0


_VAR = re.compile(r"\{\{-?\s*(.*?)\s*-?\}\}")
_TAG = re.compile(r"\{%-?\s*(.*?)\s*-?%\}")
_ALIASES = {"country_gen": "country"}  # the Russian template needs the genitive form


def jinja_parts(line: str) -> tuple[set[str], list[str]]:
    """(variable names used, control tags) in a template line; filters are ignored."""
    names = {_ALIASES.get(e.split("|")[0].strip(), e.split("|")[0].strip()) for e in _VAR.findall(line)}
    tags = [" ".join(t.split()) for t in _TAG.findall(line)]
    return names, tags


def strip_jinja(text: str, filler: str = "[X]") -> str:
    """Replace {{ ... }} with a filler and drop {% ... %}, e.g. before machine translation."""
    return _TAG.sub("", _VAR.sub(filler, text)).strip()


_ALLOWED_LATIN = {"JSON", "null"}


def latin_words(ru: str) -> list[str]:
    """Latin-script words left in a Russian text, ignoring template code and "quoted" JSON names."""
    text = _TAG.sub(" ", _VAR.sub(" ", ru))
    text = re.sub(r"\{[A-Za-z_]+\}", " ", text)  # {field}-style placeholders in errors.yaml
    text = re.sub(r'"[^"]*"', " ", text)
    return [w for w in re.findall(r"[A-Za-z][A-Za-z_]+", text) if w not in _ALLOWED_LATIN]


_TRANSLATION = {
    "en": re.compile(r"\btranslat|\binterpret", re.I),
    "ru": re.compile(r"перев[оеёа]д|толмач", re.I),
}


def mentions_translation(text: str, lang: str) -> bool:
    """Agents must never be told that messages are translated."""
    return bool(_TRANSLATION[lang].search(text))


# Replies that talk about translation (gate G3). Narrower than the materials check above, which flags any
# "interpret": the agents write "would be interpreted by our people as..." (smoke-finki-api4: both replies matched by the
# old pattern). Also left out: the figurative "translates into". Russian «перевод/перевести» also means transfer,
# move or convert («перевести диалог к вопросам...», «перевести наше предложение в цифры», smoke-finki-api3/4),
# so in Russian only phrases that can only mean translation count.
_TALKS_ABOUT_TRANSLATION = re.compile(
    r"\b(?:mis)?translat(?:ions?|ors?)\b"
    r"|\b(?:mis)?translat(?:e|es|ed|ing)\b(?!\s+(?:in)?to\b)"
    r"|\binterpreters?\b"
    r"|\bпереводчи|\bтолмач"
    r"|\b(?:ошибк|неточн|неправильн|некорректн|неверн|машинн|автоматическ)\w*\s+перев"
    r"|\bперевод\w*\s+(?:(?:ваш|наш|эт)\w*\s+)?(?:сообщени|текст|писем|письм|реплик|слов)"
    r"|\bперев\w+\s+на\s+(?:русск|английск|англ|ваш\s+язык|наш\s+язык)"
    r"|\b(?:в|при)\s+переводе\b(?!\s+на\s+(?:деньг|цифр))",
    re.I,
)


def talks_about_translation(text: str) -> bool:
    """Whether an agent's reply mentions translation, translators or interpreters, in English or Russian."""
    return bool(_TALKS_ABOUT_TRANSLATION.search(text))


_NUMBER_WORDS = re.compile(
    r"\b(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|fifteen|twenty|thirty|forty|"
    r"fifty|hundred|thousand|million|billion|half|third|quarter|decade|single|first|second)\b",
    re.I,
)


def number_words(en: str) -> list[str]:
    """Numbers written as words in English; these are checked by eye, not automatically."""
    return [w.lower() for w in _NUMBER_WORDS.findall(en)]

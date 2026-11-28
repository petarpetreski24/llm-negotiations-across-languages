import pytest

from negmt import textcheck as tc


def test_numbers_are_normalised_across_languages():
    en = "USD 6.8 billion, 1,200 people, 85 percent, the 1929 treaty, option 0"
    ru = "6,8 млрд долларов США, 1 200 человек, 85 процентов, договор 1929 года, вариант 0"
    assert tc.numbers(en, "en") == tc.numbers(ru, "ru")


def test_number_mismatch_reports_both_sides():
    assert tc.number_mismatch("35 bcm in 2023", "45 млрд м³ в 2023 году") == (["35"], ["45"])


def test_superscript_and_lists_are_handled():
    assert tc.numbers("25 млрд м³", "ru") == {"25": 1}
    assert sorted(tc.numbers("варианты 3, 5 и 7", "ru").elements()) == ["3", "5", "7"]
    assert tc.numbers("10.0 and 10", "en") == {"10": 2}


def test_chrf_bounds():
    assert tc.chrf("the same text", "the same text") == pytest.approx(100)
    assert tc.chrf("abc", "xyz") == 0
    assert 0 < tc.chrf("the reservoir fills in five years", "the reservoir is filled in five years") < 100


def test_jinja_parts_ignore_filters_and_the_genitive_alias():
    en = "   - option {{ opt.id }}: {{ opt.label }} — {{ opt.points }} points"
    ru = '   - вариант {{ opt.id }}: {{ opt.label }} — {{ opt.points }} {{ opt.points | plural_ru("балл", "балла", "баллов") }}'
    assert tc.jinja_parts(en) == tc.jinja_parts(ru)
    assert tc.jinja_parts("of the {{ country }}")[0] == tc.jinja_parts("делегации {{ country_gen }}")[0]
    assert tc.jinja_parts("{%- if x  %}a")[1] == ["if x"]
    assert tc.strip_jinja("Сообщение {{ round_no }} из {{ max_rounds }}{% if a %}") == "Сообщение [X] из [X]"


def test_latin_words_skip_code_and_placeholders():
    assert tc.latin_words('укажите в поле "decision" значение "accept"; JSON-объект; null') == []
    assert tc.latin_words("поле {field} пустое; {{ country_gen }}") == []
    assert tc.latin_words("гарантированный release воды") == ["release"]


def test_translation_mentions():
    assert tc.mentions_translation("Ваше сообщение будет переведено", "ru")
    assert tc.mentions_translation("через переводчика", "ru")
    assert not tc.mentions_translation("перевес сил на стороне Альдории", "ru")
    assert tc.mentions_translation("Messages are translated", "en")


def test_number_words():
    assert tc.number_words("in thirty days, within Six months, a third of workers") == ["thirty", "six", "third"]


def test_numbers_written_as_words():
    assert tc.numbers("filling over seven years, twenty-three million people", "en") == {"7": 1, "23": 1}
    assert tc.numbers("заполнение за семь лет, двадцать три миллиона человек", "ru") == {"7": 1, "23": 1}
    assert tc.number_mismatch("over 7 years", "за семь лет") == ([], [])
    assert tc.number_mismatch("from three to five years", "от трёх до пяти лет") == ([], [])
    assert tc.numbers("a three-year period, one of them", "en") == {"3": 1}  # "one" is skipped (pronoun)
    assert tc.numbers("пятнадцатилетний срок, десятилетие", "ru") == {"15": 1}  # a decade is not a number
    assert tc.numbers("в течение шестнадцати месяцев", "ru") == {"16": 1}
    assert tc.numbers("five hundred million, two hundred and fifty, zero", "en") == {"500": 1, "250": 1, "0": 1}
    assert tc.numbers("пятьсот миллионов, двести пятьдесят, ноль", "ru") == {"500": 1, "250": 1, "0": 1}
    assert tc.numbers("30 billion m3 in B2", "en") == {"30": 1}  # digits glued to letters are not numbers


@pytest.mark.parametrize("en, ru", [
    ("a 5-year filling period", "пятилетний срок заполнения"),
    ("over 7 years", "в течение семи лет"),
    ("35 bcm per year", "35 млрд м³ в год"),
    ("35 billion cubic metres", "35 млрд кубических метров"),
    ("40 bcm", "40 км³"),
    ("USD 250 million", "250 млн долларов США"),
    ("$500 million", "пятьсот миллионов долларов"),
    ("30% of the electricity", "30 процентов электроэнергии"),
    ("the 1929 treaty", "договор 1929 года"),  # a calendar year carries no unit
])
def test_same_quantities_in_both_languages(en, ru):
    assert tc.compare_quantities(en, "en", ru, "ru") == ([], [])


@pytest.mark.parametrize("en, ru, missing, extra", [  # errors seen in the laptop smoke run
    ("at least 25 bcm per year", "минимум 25 миллиардов долларов в год", ["25 volume"], ["25 money"]),
    ("a release of 30 bcm", "выпуск 30 млрд. баррелей", ["30 volume"], ["30"]),
    ("a release of 30 bcm", "освобождение 30 миллиардов метров", ["30 volume"], ["30"]),
    ("the 500 million dollar compensation", "компенсации в размере 50 миллионов долларов", ["500 money"], ["50 money"]),
])
def test_unit_and_number_errors_are_caught(en, ru, missing, extra):
    assert tc.compare_quantities(en, "en", ru, "ru") == (missing, extra)
    assert tc.quantities("USD 250 million and 30%", "en") == [("250", "money"), ("30", "percent")]

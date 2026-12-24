import pytest

from clipfactory.qa.speech import Heard, alike, compare, tokens


def t(*words):
    return [x.text for x in tokens(words)]


@pytest.mark.parametrize("said,digits", [
    ("seventeen fifty two", "1752"), ("in fifteen eighty two", "in 1582"), ("minus twenty-six Celsius", "minus 26 Celsius"), ("one hundred and twenty eight years", "128 years"),
    ("sixteen hundred years", "1,600 years"), ("five thousand two hundred", "5,200"), ("two million", "2,000,000"), ("fifty percent", "50%"), ("five dollars", "$5"),
    ("two thousand pounds", "\u00a32,000"), ("nought point two", "0.2"), ("nought point three three three", "0.333"), ("the point is two", "the point is 2"),
    ("eighty seven notes", "87 notes"), ("the twenty third", "the 20 third"), ("three hundred and sixty five", "365")])
def test_numbers_are_the_same_however_they_are_written(said, digits):
    assert t(*said.split()) == t(*digits.split())


def test_fillers_case_and_marks_do_not_count():
    assert t("Um,", "IT'S", "NOW!") == ["its", "now"]
    assert alike("theo", "teo") and not alike("piano", "basket")


def line(text, start=0.0, step=0.3):
    return [(w, start + i * step) for i, w in enumerate(text.split())]


def heard(text, start=0.0, step=0.3):
    return [Heard(w, a, a + 0.2, 0.9) for w, a in line(text, start, step)]


S = "The most dangerous thing in most living rooms is the piano and it has nothing to do with the weight at all"


def test_perfect_captions():
    c = compare(line(S), heard(S))
    assert c.errors == 0 and c.offset() == pytest.approx(0) and c.drift() == pytest.approx(0)


def test_wrong_words_are_found_where_they_are():
    c = compare(line(S.replace("living rooms is", "basket violin silver")), heard(S))
    assert c.errors == 3 and c.differences[0].first == 6 and c.differences[0].heard == "living rooms is" and not c.differences[0].near


def test_a_split_word_or_a_near_miss_is_not_an_error():
    c = compare(line("Theo said every day is fine"), heard("Teo said everyday is fine"))
    assert c.errors == 0 and len(c.differences) == 2


def test_missing_words_count():
    assert compare(line("we never pay anybody"), heard("we never ever want to pay anybody")).errors == 3


def test_offset_and_drift():
    assert compare(line(S, 0.35), heard(S)).offset() == pytest.approx(0.35)
    late = compare(line(S, 0, 0.32), heard(S, 0, 0.3))
    assert late.drift() == pytest.approx(0.02 * 14, abs=0.03)


def test_a_written_laugh_is_no_word():
    from clipfactory.qa.speech import tokens
    said = [t.text for t in tokens("He fell in the hole. Ha ha hahaha heh he had to laugh".split())]
    assert said == [t.text for t in tokens("He fell in the hole. he had to laugh".split())]

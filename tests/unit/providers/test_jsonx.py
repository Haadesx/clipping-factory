import time

import pytest

from clipfactory.providers.jsonx import NoJson, extract_json, strip_thinking


@pytest.mark.parametrize("text", [
    '{"a": 1}', '\ufeff {"a": 1}\n', '```json\n{"a": 1}\n```', 'Sure! Here you go:\n```\n{"a": 1}\n```\nHope it helps {smile}',
    'The answer is {"a": 1}. Done.', '{"a": 1,}', '<think>maybe {"a": 2}</think>{"a": 1}', 'maybe {"a": 2} hmm</think>\n{"a": 1}',
    'Set {x} and [1, 2] first. {"a": 1}', '```json\n{"a": 9, oops}\n```\n```json\n{"a": 1}\n```',
])
def test_finds_the_answer(text):
    assert extract_json(text) == {"a": 1}


def test_strings_survive():
    assert extract_json('{"a": "x,} </think> {", "b": "line\nbreak"}') == {"a": "x,} </think> {", "b": "line\nbreak"}
    assert extract_json('{"a": "1,]", "b": [1, 2,],}') == {"a": "1,]", "b": [1, 2]}
    assert extract_json('note {"a": {"b": [{"c": "}"}]}} end') == {"a": {"b": [{"c": "}"}]}}


@pytest.mark.parametrize("text", ["", "   ", "no idea", '{"a": 1', '{"a": NaN}', "<think>still going {\"a\": 1}", "42", "see [1] and [2]"])
def test_does_not_make_an_answer_up(text):
    with pytest.raises(NoJson):
        extract_json(text)


def test_thinking_without_closing_tag_is_no_answer():
    assert strip_thinking("<think>abc") == ""


def test_hostile_length_is_quick():
    began = time.monotonic()
    with pytest.raises(NoJson):
        extract_json("{" * 100_000)
    assert time.monotonic() - began < 20

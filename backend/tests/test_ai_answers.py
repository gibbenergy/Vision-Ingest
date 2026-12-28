"""A good answer is used, whatever text is around it."""
import ollama
import pytest

import helpers

GOOD = '{"total": 42, "note": "a } in the text"}'
ANSWERS = {
    "plain": GOOD,
    "text after": GOOD + "\n\nHope this helps!",
    "text before": "Here is the JSON:\n" + GOOD,
    "code block": f"```json\n{GOOD}\n```",
    "code block and text": f"Sure!\n```\n{GOOD}\n```\nLet me know {{if}} it's right.",
    "thinking first": "<think>The schema is {vendor, total}...</think>" + GOOD,
}


def parse(client):
    return client[0].post("/api/llm/parse", json={"markdown": "text", "template": "invoice"})


def real_answer(text):
    """The same kind of object the Ollama package gives back."""
    return ollama.ChatResponse(message=ollama.Message(role="assistant", content=text), done_reason="stop")


@pytest.mark.parametrize("kind", ANSWERS)
def test_a_good_answer_is_used(client, monkeypatch, kind):
    requests = []
    helpers.use_ollama(monkeypatch, lambda **r: requests.append(r) or real_answer(ANSWERS[kind]))
    response = parse(client)
    assert response.status_code == 200, response.text
    assert response.json()["parsed_data"] == {"total": 42, "note": "a } in the text"}
    assert [request["format"] for request in requests] == ["json"]


def test_an_empty_answer_is_asked_again_without_the_json_rule(client, monkeypatch):
    helpers.use_ollama(monkeypatch, lambda **r: real_answer("" if r["format"] == "json" else GOOD))
    assert parse(client).json()["parsed_data"]["total"] == 42


def test_a_long_number_keeps_all_its_digits(client, monkeypatch):
    """A browser would read the account number as 98765432109876540000."""
    answer = '{"account": 98765432109876543210, "lines": [{"code": 9400111899223197, "price": 1.5, "count": 123456789012345}]}'
    helpers.use_ollama(monkeypatch, lambda **r: real_answer(answer))
    assert parse(client).json()["parsed_data"] == {
        "account": "98765432109876543210",
        "lines": [{"code": "9400111899223197", "price": 1.5, "count": 123456789012345}],
    }


@pytest.mark.parametrize("text", ['[{"total": 1}, {"total": 2}]', '{"a": {"total": 1}, "b": oops}'])
def test_part_of_an_answer_is_never_used(client, monkeypatch, text):
    helpers.use_ollama(monkeypatch, lambda **r: real_answer(text))
    assert parse(client).status_code == 502

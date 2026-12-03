"""Module 3 tests: rules engine (always on) and the optional LLM client against a local fake provider."""
import csv
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from app.services.chatbot import answer, facts_for_llm, find_campaigns, money, parse_amount
from app.services.llm import LLMClient, LLMError, rewrite_answer
from app.services.marketing_analytics import summarize

SAMPLE_CSV = Path(__file__).resolve().parents[1] / "app" / "data" / "sample_marketing_data.csv"


def _sample():
    with open(SAMPLE_CSV, newline="") as f:
        return list(csv.DictReader(f))


ROWS = _sample()
NAMES = [c["campaign"] for c in summarize(ROWS)["campaigns"]]


def test_questions_route_to_the_right_answer():
    cases = {
        "How are we doing overall?": "overview",
        "Where should I spend more?": "scale",
        "Which campaign is wasting money?": "worst",
        "What should I cut?": "cut",
        "Should I pause Display?": "campaign",
        "Compare Search Brand and Search Generic": "compare",
        "Which campaign has the lowest CPA?": "rank",
        "what is my ROAS": "metric",
        "What does CTR mean?": "define",
        "What if I spend 4 lakh?": "scenario",
        "Which campaigns are declining?": "trend",
        "what's the CTR of display": "metric",
        "write me a poem": "help",
    }
    for q, intent in cases.items():
        assert answer(q, ROWS)["intent"] == intent, q


def test_numbers_come_from_the_analysis():
    overall = summarize(ROWS)["overall"]
    r = answer("How are we doing overall?", ROWS)
    assert money(overall["spend"]) in r["answer"] and money(overall["revenue"]) in r["answer"]
    assert f"{overall['roas']:.2f}x" in r["answer"]


def test_follow_up_uses_the_previous_campaign():
    first = answer("Should I pause Display?", ROWS)
    assert first["context"]["campaign"] == "Display - Awareness"
    follow = answer("what should I do about it?", ROWS, first["context"])
    assert follow["intent"] == "campaign" and follow["context"]["campaign"] == "Display - Awareness"


def test_campaign_names_tolerate_short_forms_and_typos():
    assert find_campaigns("how is lookalke doing", NAMES) == ["Meta - Lookalike"]
    assert find_campaigns("compare brand with generic", NAMES) == ["Search - Brand", "Search - Generic"]
    assert find_campaigns("how is search doing", NAMES) == []  # "search" is in two names, so it is ambiguous


def test_amounts_are_understood():
    assert parse_amount("what if I spend 3 lakh") == {"amount": 300000}
    assert parse_amount("₹2.5L budget") == {"amount": 250000}
    assert parse_amount("spend 50k") == {"amount": 50000}
    assert parse_amount("1.2 crore") == {"amount": 12000000}
    assert parse_amount("increase budget by 20%") == {"pct": 20}
    assert parse_amount("cut budget by 10%") == {"pct": -10}
    assert parse_amount("double the budget") == {"pct": 100}


def test_scenario_allocates_the_requested_total():
    r = answer("What if I spend 4 lakh?", ROWS)
    assert "₹4L" in r["answer"] and len(r["table"]["rows"]) == len(NAMES)


def test_advice_matches_modules_1_and_2():
    assert answer("Should I pause Display?", ROWS)["answer"].startswith("**Yes.**")
    assert answer("Should I pause Search Brand?", ROWS)["answer"].startswith("**No.**")
    linkedin = answer("should I cut linkedin?", ROWS)["answer"]
    assert linkedin.startswith("**No, don't cut it.**")  # profitable, so Module 2 never cuts it
    assert answer("should I increase retargeting budget?", ROWS)["answer"].startswith("**Yes.**")


def test_unknown_questions_say_so():
    r = answer("what is the capital of France", ROWS)
    assert r["intent"] == "help" and r["matched"] is False


def test_facts_for_llm_are_complete_and_formatted():
    f = facts_for_llm(ROWS)
    assert len(f["campaigns"]) == len(NAMES)
    assert f["account"]["roas"].endswith("x") and f["opportunities"] and f["failures"]
    json.dumps(f)  # must be serialisable


# ---------------------------------------------------------------- LLM client against a fake provider

class _Fake(BaseHTTPRequestHandler):
    calls: list = []
    mode = "ok"

    def do_POST(self):  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        _Fake.calls.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()}, "body": body})
        if _Fake.mode == "error":
            self.send_response(500)
            self.end_headers()
            return
        if self.path.endswith("/v1/messages"):
            out = {"content": [{"type": "text", "text": "Anthropic says hi"}], "usage": {"input_tokens": 10, "output_tokens": 4}}
        else:
            out = {"choices": [{"message": {"content": "OpenAI says hi"}}], "usage": {"prompt_tokens": 9, "completion_tokens": 3}}
        data = json.dumps(out).encode()
        self.send_response(200)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def _server():
    srv = HTTPServer(("127.0.0.1", 0), _Fake)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_port}"


def test_llm_is_off_unless_configured():
    assert LLMClient.from_settings("", "", "", "", 5) is None
    assert LLMClient.from_settings("anthropic", "", "", "", 5) is None
    assert LLMClient.from_settings("openai", "key", "", "", 5) is None  # model is required
    local = LLMClient.from_settings("openai", "", "llama3.1", "http://localhost:11434/v1", 5)
    assert local is not None and local.api_key == ""


def test_anthropic_request_and_history_handling():
    srv, url = _server()
    _Fake.calls, _Fake.mode = [], "ok"
    try:
        client = LLMClient.from_settings("anthropic", "secret", "", url, 5)
        history = [{"role": "assistant", "content": "orphan"}, {"role": "user", "content": "q1"},
                   {"role": "assistant", "content": "a1"}, {"role": "user", "content": "dangling"}]
        out = rewrite_answer(client, "Where should I spend more?", "draft", {"x": 1}, history)
        assert out["text"] == "Anthropic says hi" and out["completion_tokens"] == 4
        call = _Fake.calls[0]
        assert call["path"] == "/v1/messages" and call["headers"]["x-api-key"] == "secret"
        roles = [m["role"] for m in call["body"]["messages"]]
        assert roles == ["user", "assistant", "user"]  # starts with user, alternates, ends with the question
        assert "FACTS" in call["body"]["messages"][-1]["content"]
    finally:
        srv.shutdown()


def test_openai_compatible_request_and_errors():
    srv, url = _server()
    _Fake.calls, _Fake.mode = [], "ok"
    try:
        client = LLMClient.from_settings("openai", "", "llama3.1", url + "/v1", 5)
        assert rewrite_answer(client, "q", "draft", {}, [])["text"] == "OpenAI says hi"
        call = _Fake.calls[0]
        assert call["path"] == "/v1/chat/completions" and "authorization" not in {k.lower() for k in call["headers"]}
        assert call["body"]["messages"][0]["role"] == "system"
        _Fake.mode = "error"
        try:
            rewrite_answer(client, "q", "draft", {}, [])
            raise AssertionError("expected LLMError")
        except LLMError as exc:
            assert "500" in str(exc)
    finally:
        srv.shutdown()
    try:
        rewrite_answer(LLMClient("openai", "m", "", "http://127.0.0.1:9", 2), "q", "d", {}, [])
        raise AssertionError("expected LLMError")
    except LLMError as exc:
        assert "unreachable" in str(exc)

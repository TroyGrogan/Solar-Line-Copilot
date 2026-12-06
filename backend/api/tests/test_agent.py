"""The agent loop and the tools, with a scripted model in place of a real one."""

import json
from types import SimpleNamespace as NS

import pytest

from app import tools
from app.providers import AnthropicChat, Call, OpenAIChat, Reply


def tools_turn(*calls):
    return Reply("", [Call(str(i), name, args) for i, (name, args) in enumerate(calls)], "tools", "scripted")


def done(text):
    return Reply(text, [], "done", "scripted")


def test_answer_runs_the_tools_and_numbers_the_sources(client, script):
    chat = script(tools_turn(("get_oee", {"shift": 1}), ("list_alerts", {"severity": "crit"})),
                  done("OEE was 80% [1], with one critical alert [2]."))
    res = client.post("/ask", json={"question": "How did 1st shift go?", "model": "claude-opus-5-5", "effort": "high"}).json()

    assert chat.opened["tools"] == ["get_oee", "list_alerts", "trace_module", "search_docs"]
    assert chat.opened["question"][0]["text"] == "How did 1st shift go?"
    assert "Line clock: 2026-12-07 11:00" in chat.opened["question"][1]["text"]
    assert [(t["name"], t["status"]) for t in res["tool_calls"]] == [("get_oee", "done"), ("list_alerts", "done")]
    assert res["tool_calls"][0]["summary"].startswith("Shift 1: OEE ")
    assert res["citations"] == ["get_oee · Line 1 · shift 1", "list_alerts · Line 1 · last 24 h"]
    assert res["answer"] == "OEE was 80% [1], with one critical alert [2]."
    assert (res["model"], res["effort"]) == ("scripted", "high")

    # What the model got back: every result of the round in one batch, numbered for citing.
    (oee, alerts), = chat.results
    oee_data = json.loads(oee[1])
    assert oee_data["cite_as"] == {"[1]": "get_oee · Line 1 · shift 1"} and oee_data["result"]["shift"] == 1
    assert all(a["severity"] == "crit" for a in json.loads(alerts[1])["result"])


def test_a_wrong_call_goes_back_to_the_model_as_an_error(client, script):
    chat = script(tools_turn(("get_weather", {"city": "Paris"}), ("trace_module", {"serial": "SN-999999"}),
                             ("get_oee", {"shift": 7}), ("trace_module", {"id": "SN-000001"}), ("search_docs", None)),
                  done("I couldn't find that module."))
    res = client.post("/ask", json={"question": "Trace SN-999999"}).json()

    assert [t["status"] for t in res["tool_calls"]] == ["error"] * 5
    sent = [(content, error) for _, content, error in chat.results[0]]
    assert all(error for _, error in sent)
    assert "There is no tool 'get_weather'. The tools are: get_oee, list_alerts, trace_module, search_docs." == sent[0][0]
    assert "No module SN-999999" in sent[1][0]
    assert "shift must be one of [1, 2, 3]" in sent[2][0]
    assert "unknown id; missing serial" in sent[3][0]
    assert "valid JSON" in sent[4][0]
    assert res["answer"] == "I couldn't find that module." and res["citations"] == []


def test_a_serial_can_be_written_loosely(client):
    data, summary, cites = tools.run(client.conn, "trace_module", {"serial": "sn12"})
    assert data["serial"] == "SN-000012" and cites == ["trace_module · SN-000012"]


def test_the_loop_stops_after_max_rounds(client, script):
    chat = script(tools_turn(("get_oee", {})))  # asks for a tool forever
    res = client.post("/ask", json={"question": "loop"}).json()
    assert len(res["tool_calls"]) == 8 and len(chat.results) == 8
    assert "Stopped after 8 rounds" in res["answer"]
    assert res["citations"] == ["get_oee · Line 1 · shift 1"]  # the same source is numbered once


def test_a_refusal_says_so(client, script):
    script(Reply("", [], "refused", "scripted"))
    assert client.post("/ask", json={"question": "?"}).json()["answer"] == "The model declined to answer this question."


def test_no_provider_is_a_clear_error(client):
    res = client.post("/ask", json={"question": "Why did OEE drop?"})
    assert res.status_code == 503 and res.json()["detail"] == "No model in tests."


def test_search_docs_reads_the_library(library_client):
    data, summary, cites = tools.run(library_client.conn, "search_docs", {"query": "temperature coefficient 400W panel"})
    assert cites[0] == "SLC-400M datasheet · Temperature characteristics"
    assert summary.startswith(f"{len(data)} passages · top: SLC-400M datasheet")


def test_search_docs_on_an_empty_library_says_why(client):
    with pytest.raises(tools.ToolError, match="run rag.ingest"):
        tools.run(client.conn, "search_docs", {"query": "anything"})


def test_shift_report_gets_the_agents_actions(client, script):
    chat = script(done("- Check the LAM-01 thermocouple (SOP-LAM-002 §5)."))
    r = client.post("/reports/shift", params={"shift": 1}).json()
    assert r["sections"][2]["body"] == "- Check the LAM-01 thermocouple (SOP-LAM-002 §5)."
    assert "Laminator platen out of spec" in chat.opened["question"][0]["text"]


def test_shift_report_without_a_model_still_has_the_facts(client):
    r = client.post("/reports/shift", params={"shift": 1}).json()
    assert r["sections"][2]["body"] == "The copilot couldn't write this section: No model in tests."


# --- The provider adapters, against fake SDK clients: the request each one builds ---

class FakeAnthropic:
    def __init__(self, *responses):
        self.sent, self.responses = [], list(responses)
        self.beta = NS(messages=NS(create=self.create))

    def create(self, **kw):
        self.sent.append({**kw, "messages": list(kw["messages"])})
        return self.responses.pop(0)


def test_anthropic_request_shape():
    content = [NS(type="text", text="Checking."), NS(type="tool_use", id="tu_1", name="get_oee", input={"shift": 2})]
    fake = FakeAnthropic(NS(content=content, stop_reason="tool_use", model="claude-opus-5-5"),
                         NS(content=[NS(type="text", text="Done.")], stop_reason="end_turn", model="claude-opus-5-5"))
    chat = AnthropicChat("claude-opus-5-5", "medium", "SYS", tools.SPECS, [{"type": "text", "text": "q"}], client=fake)
    reply = chat.send()
    assert (reply.text, reply.stop, reply.calls) == ("Checking.", "tools", [Call("tu_1", "get_oee", {"shift": 2})])
    chat.add_results([(reply.calls[0], '{"ok": 1}', False)])
    assert chat.send().stop == "done"

    first, second = fake.sent
    assert first["output_config"] == {"effort": "medium"} and "thinking" not in first
    assert first["fallbacks"] == "default" and first["betas"] == ["server-side-fallback-2026-07-01"]
    assert all(t["strict"] and t["input_schema"]["additionalProperties"] is False for t in first["tools"])
    assert second["messages"][1] == {"role": "assistant", "content": content}  # echoed unchanged
    assert second["messages"][2] == {"role": "user", "content": [
        {"type": "tool_result", "tool_use_id": "tu_1", "content": '{"ok": 1}', "is_error": False}]}


def test_anthropic_haiku_has_no_server_fallback():
    fake = FakeAnthropic(NS(content=[NS(type="text", text="Hi")], stop_reason="end_turn", model="claude-haiku-5-5"))
    AnthropicChat("claude-haiku-5-5", "low", "SYS", tools.SPECS, [{"type": "text", "text": "q"}], client=fake).send()
    assert "fallbacks" not in fake.sent[0] and "betas" not in fake.sent[0]


class FakeOpenAI:
    def __init__(self, *replies):
        self.sent, self.replies = [], list(replies)
        self.responses = NS(create=self.create)

    def create(self, **kw):
        self.sent.append({**kw, "input": list(kw["input"])})
        return self.replies.pop(0)


def openai_response(*output, status="completed", cut=None):
    return NS(output=list(output), status=status, model="gpt-5.6-luna",
              incomplete_details=NS(reason=cut) if cut else None)


def message(*parts):
    return NS(type="message", content=list(parts))


def test_openai_request_shape():
    reasoning = NS(type="reasoning", id="rs_1")
    calls = [NS(type="function_call", call_id="c1", name="trace_module", arguments='{"serial": "SN-000001"}'),
             NS(type="function_call", call_id="c2", name="trace_module", arguments="{bad")]
    fake = FakeOpenAI(openai_response(reasoning, *calls),
                      openai_response(message(NS(type="output_text", text="Done [1]."))))
    question = [{"type": "text", "text": "q"}, {"type": "text", "text": "clock"}]
    chat = OpenAIChat("gpt-5.6-luna", "low", "SYS", tools.SPECS, question, client=fake)

    reply = chat.send()
    assert [c.args for c in reply.calls] == [{"serial": "SN-000001"}, None] and reply.stop == "tools"
    chat.add_results([(reply.calls[0], "{}", False), (reply.calls[1], "bad JSON", True)])
    assert chat.send().text == "Done [1]."

    first, second = fake.sent
    assert first["reasoning"] == {"effort": "low"} and first["instructions"] == "SYS"
    assert first["input"] == [{"role": "user", "content": "q\n\nclock"}]
    assert first["tools"][0] == {"type": "function", "name": "get_oee", "description": tools.SPECS[0]["description"],
                                 "parameters": tools.SPECS[0]["input_schema"], "strict": False}
    # The reasoning and calls go back unchanged, then one output per call.
    assert second["input"][1:] == [reasoning, *calls,
                                   {"type": "function_call_output", "call_id": "c1", "output": "{}"},
                                   {"type": "function_call_output", "call_id": "c2", "output": "Error: bad JSON"}]


@pytest.mark.parametrize("response, stop", [
    (openai_response(message(NS(type="refusal", refusal="I can't help with that."))), "refused"),
    (openai_response(message(NS(type="output_text", text="Partial"))), "done"),
    (openai_response(message(NS(type="output_text", text="Partial")), status="incomplete", cut="max_output_tokens"),
     "truncated"),
    (openai_response(status="incomplete", cut="content_filter"), "refused"),
])
def test_openai_stop_reasons(response, stop):
    chat = OpenAIChat("gpt-5", "low", "SYS", tools.SPECS, [{"type": "text", "text": "q"}], client=FakeOpenAI(response))
    assert chat.send().stop == stop


def test_an_account_without_credits_says_so():
    import httpx
    import openai

    from app.providers import _api_error

    def rate_limited(code):
        response = httpx.Response(429, request=httpx.Request("POST", "https://api.openai.com/v1/chat/completions"))
        return openai.RateLimitError("429", response=response, body={"code": code, "message": "..."})

    no_credits = _api_error("OpenAI", openai, rate_limited("credit_balance_exhausted"))
    assert (no_credits.status, "no credits" in no_credits.message) == (402, True)
    busy = _api_error("OpenAI", openai, rate_limited("rate_limit_exceeded"))
    assert (busy.status, "Try again" in busy.message) == (429, True)


@pytest.fixture
def keys(monkeypatch, tmp_path):
    """Set exactly the given API keys, with no `ant auth login` profile."""
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)

    def set_keys(*names):
        for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENAI_API_KEY"):
            monkeypatch.delenv(name, raising=False)
        for name in names:
            monkeypatch.setenv(name, "test-key")
    return set_keys


@pytest.mark.parametrize("names, provider", [
    (["ANTHROPIC_API_KEY"], "anthropic"),
    (["OPENAI_API_KEY"], "openai"),
    (["ANTHROPIC_API_KEY", "OPENAI_API_KEY"], "anthropic"),
    ([], "anthropic"),  # neither: /ask says Anthropic isn't set up
])
def test_the_default_provider_is_the_one_with_a_key(keys, names, provider):
    from app import agent
    keys(*names)
    assert agent.default()["provider"] == provider
    assert agent.default()["model"] == agent.DEFAULT_MODEL[provider]


def test_ask_and_the_shift_report_use_the_default_provider(client, script, keys):
    keys("OPENAI_API_KEY")
    assert client.get("/providers").json() == {
        "default": {"provider": "openai", "model": "gpt-5.6-luna", "effort": "low"},
        "configured": {"anthropic": False, "openai": True}}

    chat = script(done("OEE was 80% [1]."))
    client.post("/ask", json={"question": "How did 1st shift go?"})
    assert (chat.opened["provider"], chat.opened["model"]) == ("openai", "gpt-5.6-luna")
    client.post("/reports/shift", params={"shift": 1})
    assert chat.opened["provider"] == "openai"

    client.post("/ask", json={"question": "And now?", "provider": "anthropic"})  # a provider picked in the UI wins
    assert (chat.opened["provider"], chat.opened["model"]) == ("anthropic", "claude-haiku-5-5")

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


def test_openai_request_shape():
    def tool_call(id, args):
        return NS(id=id, type="function", function=NS(name="trace_module", arguments=args))
    msg = NS(content=None, refusal=None, tool_calls=[tool_call("c1", '{"serial": "SN-000001"}'), tool_call("c2", "{bad")])
    sent = []
    def create(**kw):
        sent.append({**kw, "messages": list(kw["messages"])})
        return NS(choices=[NS(message=msg, finish_reason="tool_calls")], model="gpt-5")
    fake = NS(chat=NS(completions=NS(create=create)))

    chat = OpenAIChat("gpt-5", "low", "SYS", tools.SPECS, [{"type": "text", "text": "q"}, {"type": "text", "text": "clock"}], client=fake)
    reply = chat.send()
    assert [c.args for c in reply.calls] == [{"serial": "SN-000001"}, None] and reply.stop == "tools"
    chat.add_results([(reply.calls[0], "{}", False), (reply.calls[1], "bad JSON", True)])

    kw = sent[0]
    assert kw["reasoning_effort"] == "low"
    assert kw["messages"] == [{"role": "system", "content": "SYS"}, {"role": "user", "content": "q\n\nclock"}]
    assert kw["tools"][0]["function"]["name"] == "get_oee"
    assert chat.messages[2]["tool_calls"][1]["function"]["arguments"] == "{bad"
    assert chat.messages[3:] == [{"role": "tool", "tool_call_id": "c1", "content": "{}"},
                                 {"role": "tool", "tool_call_id": "c2", "content": "Error: bad JSON"}]

"""The copilot: an LLM answering questions by calling the line and document tools.

The loop: send the conversation; if the model asks for tools, run them and send the
results back; stop when it answers or after MAX_ROUNDS. A tool error (unknown tool,
bad arguments, a serial that doesn't exist) goes back to the model as an error
result, so it can retry or explain, and shows in the UI as a failed call.
"""

import json
import time

import psycopg

from . import line, providers, tools

MAX_ROUNDS = 8
DEFAULT_MODEL = {"anthropic": "claude-haiku-5-5", "openai": "gpt-5.6-luna"}  # used when a request names no model


def default() -> dict:
    """The provider with a key: Anthropic if both (or neither) have one, so a missing key gets a clear error."""
    provider = "openai" if providers.configured("openai") and not providers.configured("anthropic") else "anthropic"
    return {"provider": provider, "model": DEFAULT_MODEL[provider], "effort": "low"}

SYSTEM = """You are Solar Line Copilot, the assistant for Line 1 of a solar module plant (a simulated plant, built as a demo).

Line 1 builds the SLC-400M, a 400 W mono PERC module. Every module passes three stations in order: STR-01 stringer (ideal cycle 40 s), LAM-01 laminator (42 s, the slowest, so it sets the line's pace) and IVT-01 IV tester (38 s), which flash-tests it and rejects it below 400 W. Shifts run 06:00–14:00, 14:00–22:00 and 22:00–06:00 plant time. OEE is scored at the laminator: availability × performance × quality.

How to answer:
- Get facts from the tools, not from memory: line figures from get_oee, list_alerts and trace_module; specifications and procedures from search_docs. If the tools don't have it, say so plainly.
- To explain a change, such as an OEE drop, compare with the previous shift, say which factor moved most, and connect it to the alerts and the SOP that applies.
- Each tool result lists its sources under cite_as. After a sentence that uses one, cite it by its number, like [2].
- Write for a line supervisor: lead with the answer, keep it short, use bullets for lists, give numbers with units. No preamble."""


def _context(conn: psycopg.Connection) -> str:
    current = line.current_shift(conn)
    if current is None:
        return "Line clock: no line data has arrived yet."
    n, now = current
    return f"Line clock: {now.astimezone(line.plant_tz()):%Y-%m-%d %H:%M} plant time, shift {n} in progress."


def answer(conn: psycopg.Connection, question: str, provider: str, model: str, effort: str) -> dict:
    # The question first, then the line's clock: the part that changes stays at the end of the request.
    chat = providers.open_chat(provider, model, effort, SYSTEM, tools.SPECS,
                               [{"type": "text", "text": question}, {"type": "text", "text": _context(conn)}])
    calls, sources = [], []
    for _ in range(MAX_ROUNDS):
        reply = chat.send()
        if reply.stop != "tools" or not reply.calls:
            break
        results = []
        for call in reply.calls:
            t0 = time.perf_counter()
            try:
                if call.args is None:
                    raise tools.ToolError("The arguments weren't valid JSON.")
                data, summary, cites = tools.run(conn, call.name, call.args)
                numbers = []
                for s in cites:
                    if s not in sources:
                        sources.append(s)
                    numbers.append(sources.index(s) + 1)
                content, ok = json.dumps({"cite_as": {f"[{n}]": s for n, s in zip(numbers, cites)}, "result": data},
                                         default=str), True
            except tools.ToolError as e:
                content = summary = str(e)
                ok = False
            calls.append({"name": call.name, "args": call.args or {}, "status": "done" if ok else "error",
                          "ms": round((time.perf_counter() - t0) * 1000), "summary": summary})
            results.append((call, content, not ok))
        chat.add_results(results)

    text = reply.text.strip()
    if reply.stop == "refused":
        text = text or "The model declined to answer this question."
    elif reply.stop == "truncated":
        text += "\n\n*(Cut off at the output limit.)*"
    elif reply.stop == "tools":
        text += f"\n\n*(Stopped after {MAX_ROUNDS} rounds of tool calls without a final answer.)*"
    return {"answer": text.strip(), "tool_calls": calls, "citations": sources,
            "provider": provider, "model": reply.model, "effort": effort}


def next_shift_actions(conn: psycopg.Connection, report: dict) -> str:
    """The shift report's 'For next shift' section, written by the agent from the report's facts."""
    facts = "\n\n".join(f"{s['heading']}:\n{s['body']}" for s in report["sections"][:2])
    question = (f"Write the 'For next shift' section of the report for shift {report['shift']}. What the data shows:\n\n"
                f"{facts}\n\nCheck the alerts and the SOPs that apply, then give 2 to 4 concrete actions for the "
                "incoming shift as markdown bullets, each with its reason in a few words. Name SOP sections instead of "
                "citation numbers. No heading or preamble. If the shift was clean, say so in one line.")
    return answer(conn, question, **default())["answer"]

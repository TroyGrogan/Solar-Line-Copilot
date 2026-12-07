# API and agent

FastAPI over the line's PostgreSQL tables and the document library, plus the copilot agent behind `/ask` and the shift report.

| File | What |
|---|---|
| `app/main.py` | Endpoints. Each request gets its own database connection. |
| `app/line.py` | Line data: OEE, stations, alerts, traces, the shift report's facts |
| `app/library.py` | Documents, extracted specs, search (BM25 from `rag/`) |
| `app/tools.py` | The agent's four tools: `get_oee`, `list_alerts`, `trace_module`, `search_docs` |
| `app/providers.py` | One conversation interface over the Anthropic and OpenAI APIs |
| `app/agent.py` | The tool-calling loop, the system prompt, the shift report's "For next shift" section |

## How `/ask` works

```
question ─▶ model ─▶ tool calls? ──yes──▶ run each tool against PostgreSQL ─▶ results back to the model ─┐
                ▲                                                                                       │
                └───────────────────────────────────────────────────────────────────────────────────────┘
                     no ─▶ answer + every tool call (name, args, time, summary) + numbered sources
```

1. The model gets the question, the line's current clock and shift, and the four tool definitions. The system prompt describes the line (stations, bottleneck, shifts) and says to take facts from the tools, not from memory.
2. It may call several tools in one round, and all of a round's results go back together. A result is JSON, plus a `cite_as` list numbering its sources (`[1] get_oee · Line 1 · shift 2`, `[3] SOP-LAM-002 · 4.1 Platen temperature`). The model cites those numbers, and the UI lists the sources in the same order.
3. The loop stops when the model answers, or after 8 rounds. A refusal or an answer cut off at the output limit is reported as such, not passed off as a normal answer.

The UI shows each tool call as it ran: its arguments, how long it took, a one-line summary, and whether it failed.

### When the model calls the wrong tool

A bad call never fails the request. It goes back to the model as an error result, so the model can correct itself or explain:

| The model… | It gets back |
|---|---|
| calls a tool that doesn't exist | `There is no tool 'get_weather'. The tools are: get_oee, list_alerts, trace_module, search_docs.` |
| passes an argument the tool doesn't take, or leaves one out | `Bad arguments for trace_module: unknown id; missing serial` |
| passes a value outside the allowed set | `get_oee: shift must be one of [1, 2, 3], not 7.` |
| asks for something that isn't there | `No module SN-999999. Serials look like SN-000123.` |
| sends arguments that aren't valid JSON (OpenAI) | `The arguments weren't valid JSON.` |

On Claude, the tools are declared `strict`, so arguments always match the schema; the checks above still cover calls to the wrong tool, missing data, and OpenAI. A serial can be written loosely: `123`, `SN123` and `SN-000123` are the same module.

### Providers

| | Anthropic | OpenAI |
|---|---|---|
| API | Messages API (`anthropic` SDK) | Responses API (`openai` SDK): gpt-5.5 and later only accept tools with a reasoning effort here, not in Chat Completions |
| Default model (effort low) | `claude-haiku-5-5` | `gpt-5.6-luna` |
| Default provider when | it has a key (also when both or neither do) | only it has a key |
| Effort (UI: Low / Med / High) | `output_config.effort`; thinking is adaptive | `reasoning.effort` |
| Tool errors | `tool_result` with `is_error: true` | `function_call_output` starting `Error:` |
| Refusals | Server-side fallback on Opus 5.5 and Sonnet 5.5: if the model declines, the API re-runs the request on a fallback model in the same call. The answer shows which model replied. | a `refusal` part or a `content_filter` cut-off reported as a refusal |

Each provider keeps its conversation in its own message format and only ever appends to it. Claude's thinking blocks and OpenAI's reasoning items are tied to the conversation they came from, so they go back unchanged.

API errors are translated into a status and a plain message for the UI: a bad key, an unknown model, a rate or spend limit, an account out of credits, a timeout (120 s), or a provider that isn't set up.

### The shift report

`POST /reports/shift` builds the facts from the data: what happened and the impact on OEE. It then asks the agent, on the default provider and model, to write "For next shift": 2–4 actions, each with its reason, after checking the alerts and SOPs. Without a model the report still has its facts, and that section says why it's missing.

## Credentials

```bash
ant auth login                          # or: export ANTHROPIC_API_KEY=...
export OPENAI_API_KEY=...               # only for the OpenAI provider
```

In Docker, put the keys in `.env`. Set a monthly spend limit on each provider's console.

## Tests

```bash
TEST_DATABASE_URL=postgresql://solar:solar@localhost:5432/solar_line .venv/bin/pytest
```

No test calls a real model. A scripted stand-in drives the real loop and tools against a test database: tool results and citations, every kind of bad call, the 8-round limit, refusals, and the shift report with and without a model. Fake SDK clients check the exact request each provider builds: strict tools, effort, fallbacks only where supported, tool results in one message, and assistant turns echoed unchanged.

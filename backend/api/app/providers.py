"""The provider layer: one conversation interface over the Anthropic and OpenAI APIs.

The agent loop (agent.py) only sees `send()`, which returns the model's text and any
tool calls, and `add_results()`, which hands back what the tools returned. Each class
keeps its conversation in its own API's message format and appends to it, never
rewriting what was sent.
"""

import json
import os
from dataclasses import dataclass
from pathlib import Path

import anthropic
import openai

TIMEOUT_S = 120
MAX_TOKENS = 16000
# Claude models with server-side refusal fallback: if the model declines, the API re-runs the
# request on a model chosen for that refusal category, inside the same call.
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}


@dataclass
class Call:
    id: str
    name: str
    args: dict | None  # None: the model sent arguments that aren't valid JSON


@dataclass
class Reply:
    text: str
    calls: list[Call]
    stop: str  # tools | done | refused | truncated
    model: str  # the model that answered (differs from the one asked after a fallback)


class ProviderError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status, self.message = status, message


def _api_error(provider: str, sdk, e: Exception) -> ProviderError:
    """The SDK's exception as an HTTP status and a message for the UI. Most specific first."""
    if isinstance(e, sdk.AuthenticationError):
        return ProviderError(502, f"{provider} rejected the API key. Check it in .env.")
    if isinstance(e, sdk.PermissionDeniedError):
        return ProviderError(502, f"{provider}: this key can't use that model or feature.")
    if isinstance(e, sdk.NotFoundError):
        return ProviderError(400, f"{provider} doesn't know that model.")
    if isinstance(e, sdk.RateLimitError):
        return ProviderError(429, f"{provider} rate limit or spend limit reached. Try again shortly.")
    if isinstance(e, sdk.BadRequestError):
        return ProviderError(400, f"{provider} rejected the request: {e.message}")
    if isinstance(e, sdk.APIStatusError):
        return ProviderError(502, f"{provider} error {e.status_code}: {e.message}")
    if isinstance(e, sdk.APITimeoutError):
        return ProviderError(504, f"{provider} took longer than {TIMEOUT_S} s.")
    if isinstance(e, sdk.APIConnectionError):
        return ProviderError(502, f"Can't reach {provider}. Check the network.")
    raise e


class AnthropicChat:
    def __init__(self, model: str, effort: str, system: str, tools: list[dict], question: list[dict], client=None):
        if client is None:
            # Credentials: ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, or a profile from `ant auth login`.
            if not (os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")
                    or (Path.home() / ".config" / "anthropic").exists()):
                raise ProviderError(503, "Anthropic isn't set up: put ANTHROPIC_API_KEY in .env (or run `ant auth login`).")
            client = anthropic.Anthropic(timeout=TIMEOUT_S)
        self.client, self.model, self.effort, self.system = client, model, effort, system
        self.tools = [{**t, "strict": True} for t in tools]  # arguments always match the schema
        self.messages = [{"role": "user", "content": question}]

    def send(self) -> Reply:
        extra = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"} if self.model in FALLBACK_MODELS else {}
        try:
            r = self.client.beta.messages.create(
                model=self.model, max_tokens=MAX_TOKENS, system=self.system, tools=self.tools, messages=self.messages,
                output_config={"effort": self.effort},  # thinking is adaptive: effort sets how much
                cache_control={"type": "ephemeral"},  # each round re-sends the conversation so far
                **extra)
        except anthropic.APIError as e:
            raise _api_error("Anthropic", anthropic, e) from None
        # Append the whole content unchanged: thinking blocks are tied to the conversation they came from.
        self.messages.append({"role": "assistant", "content": r.content})
        calls = [Call(b.id, b.name, b.input) for b in r.content if b.type == "tool_use"]
        stop = {"tool_use": "tools", "end_turn": "done", "refusal": "refused", "max_tokens": "truncated"}.get(r.stop_reason, "done")
        return Reply("".join(b.text for b in r.content if b.type == "text"), calls, stop, r.model)

    def add_results(self, results: list[tuple[Call, str, bool]]) -> None:
        # Every result of a round goes back in one message.
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call.id, "content": content, "is_error": error}
            for call, content, error in results]})


class OpenAIChat:
    def __init__(self, model: str, effort: str, system: str, tools: list[dict], question: list[dict], client=None):
        if client is None:
            if not os.getenv("OPENAI_API_KEY"):
                raise ProviderError(503, "OpenAI isn't set up: put OPENAI_API_KEY in .env.")
            client = openai.OpenAI(timeout=TIMEOUT_S)
        self.client, self.model, self.effort = client, model, effort
        self.tools = [{"type": "function", "function": {"name": t["name"], "description": t["description"],
                                                        "parameters": t["input_schema"]}} for t in tools]
        text = "\n\n".join(block["text"] for block in question)
        self.messages = [{"role": "system", "content": system}, {"role": "user", "content": text}]

    def send(self) -> Reply:
        try:
            r = self.client.chat.completions.create(model=self.model, messages=self.messages, tools=self.tools,
                                                    reasoning_effort=self.effort, max_completion_tokens=MAX_TOKENS)
        except openai.APIError as e:
            raise _api_error("OpenAI", openai, e) from None
        choice = r.choices[0]
        msg = choice.message
        calls = []
        for tc in msg.tool_calls or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = None
            calls.append(Call(tc.id, tc.function.name, args if isinstance(args, dict) else None))
        turn = {"role": "assistant", "content": msg.content or ""}
        if msg.tool_calls:
            turn["tool_calls"] = [{"id": tc.id, "type": "function",
                                   "function": {"name": tc.function.name, "arguments": tc.function.arguments}}
                                  for tc in msg.tool_calls]
        self.messages.append(turn)
        if msg.refusal or choice.finish_reason == "content_filter":
            stop = "refused"
        else:
            stop = {"tool_calls": "tools", "stop": "done", "length": "truncated"}.get(choice.finish_reason, "done")
        return Reply(msg.content or "", calls, stop, r.model)

    def add_results(self, results: list[tuple[Call, str, bool]]) -> None:
        for call, content, error in results:  # OpenAI has no error flag: say it in the content
            self.messages.append({"role": "tool", "tool_call_id": call.id, "content": f"Error: {content}" if error else content})


def open_chat(provider: str, model: str, effort: str, system: str, tools: list[dict], question: list[dict]):
    return {"anthropic": AnthropicChat, "openai": OpenAIChat}[provider](model, effort, system, tools, question)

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
        if getattr(e, "code", None) in ("insufficient_quota", "credit_balance_exhausted"):  # OpenAI: waiting won't help
            return ProviderError(402, f"{provider} account has no credits left. Add credits in its billing settings.")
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


def configured(provider: str) -> bool:
    """Whether this provider has credentials to try."""
    if provider == "anthropic":  # ANTHROPIC_API_KEY, ANTHROPIC_AUTH_TOKEN, or a profile from `ant auth login`
        return bool(os.getenv("ANTHROPIC_API_KEY") or os.getenv("ANTHROPIC_AUTH_TOKEN")
                    or (Path.home() / ".config" / "anthropic").exists())
    return bool(os.getenv("OPENAI_API_KEY"))


class AnthropicChat:
    def __init__(self, model: str, effort: str, system: str, tools: list[dict], question: list[dict], client=None):
        if client is None:
            if not configured("anthropic"):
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
    """The Responses API: newer models (gpt-5.5 and later) only take tools with a reasoning effort here."""

    def __init__(self, model: str, effort: str, system: str, tools: list[dict], question: list[dict], client=None):
        if client is None:
            if not configured("openai"):
                raise ProviderError(503, "OpenAI isn't set up: put OPENAI_API_KEY in .env.")
            client = openai.OpenAI(timeout=TIMEOUT_S)
        self.client, self.model, self.effort, self.system = client, model, effort, system
        # Not strict: strict mode can't express optional arguments (shift, severity, k). tools.run checks them.
        self.tools = [{"type": "function", "name": t["name"], "description": t["description"],
                       "parameters": t["input_schema"], "strict": False} for t in tools]
        text = "\n\n".join(block["text"] for block in question)
        self.input = [{"role": "user", "content": text}]

    def send(self) -> Reply:
        try:
            r = self.client.responses.create(model=self.model, instructions=self.system, input=self.input,
                                             tools=self.tools, reasoning={"effort": self.effort},
                                             max_output_tokens=MAX_TOKENS)
        except openai.APIError as e:
            raise _api_error("OpenAI", openai, e) from None
        # Append the output unchanged: reasoning items go back alongside the calls they led to.
        self.input += r.output
        text, calls, refused = [], [], False
        for item in r.output:
            if item.type == "function_call":
                try:
                    args = json.loads(item.arguments or "{}")
                except json.JSONDecodeError:
                    args = None
                calls.append(Call(item.call_id, item.name, args if isinstance(args, dict) else None))
            elif item.type == "message":
                for part in item.content:
                    if part.type == "output_text":
                        text.append(part.text)
                    elif part.type == "refusal":
                        refused = True
        cut = r.incomplete_details.reason if r.status == "incomplete" and r.incomplete_details else None
        if refused or cut == "content_filter":
            stop = "refused"
        elif cut == "max_output_tokens":
            stop = "truncated"
        else:
            stop = "tools" if calls else "done"
        return Reply("".join(text), calls, stop, r.model)

    def add_results(self, results: list[tuple[Call, str, bool]]) -> None:
        for call, content, error in results:  # OpenAI has no error flag: say it in the output
            self.input.append({"type": "function_call_output", "call_id": call.id,
                               "output": f"Error: {content}" if error else content})


def open_chat(provider: str, model: str, effort: str, system: str, tools: list[dict], question: list[dict]):
    return {"anthropic": AnthropicChat, "openai": OpenAIChat}[provider](model, effort, system, tools, question)

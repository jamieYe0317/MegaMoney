"""Anthropic Claude, through the Messages API.

    sdk: https://github.com/anthropics/anthropic-sdk-python
"""

import json
from functools import lru_cache

import anthropic

from . import Call

# Models whose safety classifiers can decline a request and that accept the
# server-side fallback, which re-runs a declined request on another model.
FALLBACK_MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


@lru_cache(maxsize=1)
def _client() -> anthropic.Anthropic:
    return anthropic.Anthropic()   # reads ANTHROPIC_API_KEY; retries 429 and 5xx itself


class Chat:
    def __init__(self, model: str, system: str, tools: list, history: list, message: str):
        self.model, self.system = model, system
        self.tools = [{"name": name, "description": description,
                       "input_schema": {"type": "object", "properties": properties}}
                      for name, description, properties in tools]
        self.messages = [{"role": m["role"], "content": m["content"]} for m in history]
        self.messages.append({"role": "user", "content": message})

    def step(self, allow_tools: bool) -> tuple[str, list[Call]]:
        request = dict(
            model=self.model, max_tokens=16000, system=self.system, tools=self.tools,
            tool_choice={"type": "auto" if allow_tools else "none"},
            output_config={"effort": "medium"}, messages=self.messages)
        if self.model in FALLBACK_MODELS:
            response = _client().beta.messages.create(
                betas=[FALLBACK_BETA], fallbacks="default", **request)
        else:
            response = _client().messages.create(**request)
        if response.stop_reason == "refusal":
            return "The model declined to answer this request.", []
        # Keep the whole turn, thinking blocks included: the next request in
        # this tool loop must send them back unchanged.
        self.messages.append({"role": "assistant", "content": response.content})
        calls = [Call(block.id, block.name, dict(block.input))
                 for block in response.content if block.type == "tool_use"]
        text = "".join(block.text for block in response.content if block.type == "text")
        return text.strip(), calls

    def revise(self, answer: str, note: str) -> None:
        """Send the model a note on its answer (already in messages), for another try."""
        if self.messages and self.messages[-1]["role"] == "assistant" and not self.messages[-1]["content"]:
            self.messages.pop()   # an empty turn cannot be sent back
        self.messages.append({"role": "user", "content": note})

    def add_results(self, results: list[tuple[Call, dict]]) -> None:
        # All results go back in one user message.
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call.id, "content": json.dumps(result),
             "is_error": "error" in result}
            for call, result in results]})

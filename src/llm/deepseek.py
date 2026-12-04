"""DeepSeek, through its OpenAI-compatible Chat Completions API.

    guide: https://api-docs.deepseek.com/guides/tool_calls
"""

import json
import os
from functools import lru_cache

from openai import OpenAI

from . import Call


@lru_cache(maxsize=1)
def _client() -> OpenAI:
    return OpenAI(api_key=os.environ["DEEPSEEK_API_KEY"], base_url="https://api.deepseek.com")


class Chat:
    def __init__(self, model: str, system: str, tools: list, history: list, message: str):
        self.model = model
        self.tools = [{"type": "function", "function": {
                           "name": name, "description": description,
                           "parameters": {"type": "object", "properties": properties}}}
                      for name, description, properties in tools]
        self.messages = [{"role": "system", "content": system}]
        self.messages += [{"role": m["role"], "content": m["content"]} for m in history]
        self.messages.append({"role": "user", "content": message})

    def step(self, allow_tools: bool) -> tuple[str, list[Call]]:
        response = _client().chat.completions.create(
            model=self.model, messages=self.messages, tools=self.tools,
            tool_choice="auto" if allow_tools else "none")
        message = response.choices[0].message
        # Keep the whole message: in thinking mode it carries reasoning the
        # next request in this tool loop must send back.
        self.messages.append(message.model_dump(exclude_none=True))
        calls = [Call(c.id, c.function.name, json.loads(c.function.arguments or "{}"))
                 for c in message.tool_calls or []]
        return (message.content or "").strip(), calls

    def revise(self, answer: str, note: str) -> None:
        """Send the model a note on its answer (already in messages), for another try."""
        self.messages.append({"role": "user", "content": note})

    def add_results(self, results: list[tuple[Call, dict]]) -> None:
        self.messages += [{"role": "tool", "tool_call_id": call.id, "content": json.dumps(result)}
                          for call, result in results]

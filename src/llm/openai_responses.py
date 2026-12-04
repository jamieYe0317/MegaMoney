"""OpenAI, through the Responses API (the GPT-6 models require it).

    guide: https://developers.openai.com/api/docs/guides/function-calling
"""

import json
from functools import lru_cache

from openai import OpenAI

from . import Call


@lru_cache(maxsize=1)
def _client() -> OpenAI:
    return OpenAI()   # reads OPENAI_API_KEY; retries 429 and 5xx itself


class Chat:
    def __init__(self, model: str, system: str, tools: list, history: list, message: str):
        self.model, self.system = model, system
        # strict=False: our tool arguments are optional, which strict mode forbids.
        self.tools = [{"type": "function", "name": name, "description": description,
                       "parameters": {"type": "object", "properties": properties},
                       "strict": False}
                      for name, description, properties in tools]
        self.input = [{"role": m["role"], "content": m["content"]} for m in history]
        self.input.append({"role": "user", "content": message})

    def step(self, allow_tools: bool) -> tuple[str, list[Call]]:
        # store=False keeps the bank data out of OpenAI's stored responses; the
        # model's reasoning then travels with us, encrypted, between tool calls.
        response = _client().responses.create(
            model=self.model, instructions=self.system, input=self.input, tools=self.tools,
            tool_choice="auto" if allow_tools else "none",
            store=False, include=["reasoning.encrypted_content"])
        self.input += response.output
        calls = [Call(item.call_id, item.name, json.loads(item.arguments or "{}"))
                 for item in response.output if item.type == "function_call"]
        return (response.output_text or "").strip(), calls

    def revise(self, answer: str, note: str) -> None:
        """Send the model a note on its answer (already in input), for another try."""
        self.input.append({"role": "user", "content": note})

    def add_results(self, results: list[tuple[Call, dict]]) -> None:
        self.input += [{"type": "function_call_output", "call_id": call.id,
                        "output": json.dumps(result)}
                       for call, result in results]

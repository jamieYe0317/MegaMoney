"""Google Gemini.

    sdk: https://googleapis.github.io/python-genai/
"""

import logging
import os
import random
import threading
import time

from google import genai
from google.genai import errors, types

from . import Call

MAX_RETRIES = 5

logging.getLogger("google_genai.models").setLevel(logging.ERROR)

_client = None
# Two threads that both made a client would drop one, and the dropped client
# closes the connection it shares.
_client_lock = threading.Lock()


def _generate(model: str, contents: list, config: types.GenerateContentConfig):
    global _client
    with _client_lock:
        if _client is None:
            _client = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    for attempt in range(MAX_RETRIES):
        try:
            return _client.models.generate_content(model=model, contents=contents, config=config)
        except errors.APIError as error:
            # 429 is the rate limit; 5xx means the model is briefly overloaded.
            retryable = error.code == 429 or (error.code or 0) >= 500
            if not retryable or attempt == MAX_RETRIES - 1:
                raise
            time.sleep(min(30, 2 * 2 ** attempt) + random.uniform(0, 1))


class Chat:
    def __init__(self, model: str, system: str, tools: list, history: list, message: str):
        self.model, self.system = model, system
        self.tools = [types.Tool(function_declarations=[
            types.FunctionDeclaration(
                name=name, description=description,
                parameters_json_schema={"type": "object", "properties": properties})
            for name, description, properties in tools])]
        self.contents = [types.Content(role="user" if m["role"] == "user" else "model",
                                       parts=[types.Part(text=m["content"])])
                         for m in history]
        self.contents.append(types.Content(role="user", parts=[types.Part(text=message)]))

    def step(self, allow_tools: bool) -> tuple[str, list[Call]]:
        config = types.GenerateContentConfig(
            system_instruction=self.system, temperature=0, tools=self.tools,
            tool_config=types.ToolConfig(function_calling_config=types.FunctionCallingConfig(
                mode="AUTO" if allow_tools else "NONE")),
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True))
        response = _generate(self.model, self.contents, config)
        calls = [Call(c.id or "", c.name, dict(c.args or {})) for c in response.function_calls or []]
        if calls:
            self.contents.append(response.candidates[0].content)
            return "", calls
        return (response.text or "").strip(), []

    def revise(self, answer: str, note: str) -> None:
        """Send the model its answer back with a note, for another try."""
        self.contents.append(types.Content(role="model", parts=[types.Part(text=answer)]))
        self.contents.append(types.Content(role="user", parts=[types.Part(text=note)]))

    def add_results(self, results: list[tuple[Call, dict]]) -> None:
        self.contents.append(types.Content(role="user", parts=[
            types.Part.from_function_response(name=call.name, response=result)
            for call, result in results]))

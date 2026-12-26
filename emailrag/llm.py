"""Talk to the local LLM (Mistral) through Ollama, and measure how long it takes."""

import time

import ollama

from . import config


def chat(messages, json_schema=None, temperature=0.2):
    """Send a conversation to the local model. Returns (reply text, timing stats).

    json_schema, if given, forces the reply to be JSON matching that schema.
    """
    started = time.perf_counter()
    response = ollama.chat(
        model=config.LLM_MODEL,
        messages=messages,
        format=json_schema,
        options={"temperature": temperature, "num_ctx": config.LLM_CONTEXT_TOKENS},
    )
    output_tokens = response.eval_count or 0
    generation_seconds = (response.eval_duration or 0) / 1e9
    stats = {
        "seconds": time.perf_counter() - started,
        "model_load_seconds": (response.load_duration or 0) / 1e9,
        "prompt_tokens": response.prompt_eval_count or 0,
        "prompt_seconds": (response.prompt_eval_duration or 0) / 1e9,
        "output_tokens": output_tokens,
        "tokens_per_second": output_tokens / generation_seconds if generation_seconds else 0.0,
    }
    return response.message.content, stats

"""
Connection to the ML Cloud LLM gateway.

Each user puts their OWN key into .env - keys are never shared or committed.
"""

import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

MODELS = [
    "google/gemma-4-31B-it-qat-w4a16-ct",
    "deepseek-ai/DeepSeek-V4.1-Flash-1017",
    "Qwen/Qwen3.6-35B-A3B",
]
DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "deepseek-ai/DeepSeek-V4.1-Flash-1017")


def get_client():
    """Return a client for the ML Cloud LLM gateway."""
    api_key = os.getenv("MLCLOUD_API_KEY")
    if not api_key:
        raise RuntimeError("MLCLOUD_API_KEY is missing - add it to your .env file.")
    base_url = os.getenv("MLCLOUD_BASE_URL", "https://llm.mlcloud.uni-tuebingen.de/v1")
    return OpenAI(base_url=base_url, api_key=api_key)

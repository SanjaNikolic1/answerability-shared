import os
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()  # read the .env file
MODELS = [
    "google/gemma-4-31B-it-qat-w4a16-ct",
    "deepseek-ai/DeepSeek-V4.1-Flash-1017",
    "Qwen/Qwen3.6-35B-A3B",
]
DEFAULT_MODEL = os.getenv("DEFAULT_MODEL", "deepseek-ai/DeepSeek-V4.1-Flash-1017")

def get_client():
    # 1. Read the API key from the environment
    api_key = os.getenv("MLCLOUD_API_KEY")

    # 2. If there is no key, stop with a helpful message
    if not api_key:
        raise RuntimeError("MLCLOUD_API_KEY is missing - add it to your .env file.")

    # 3. Read the base URL, with a default if it's not set
    base_url = os.getenv("MLCLOUD_BASE_URL", "https://llm.mlcloud.uni-tuebingen.de/v1")

    # 4. Create the client and return it
    return OpenAI(base_url=base_url, api_key=api_key)
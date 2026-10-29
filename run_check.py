"""
Run the answerability check on one question and save the result as JSON.

Usage (with your own key in .env):
    python run_check.py "How does heat shock change gene expression in mouse T cells?" GSE91061 GSE309002
    python run_check.py "<question>" GSE91061 --model Qwen/Qwen3.6-35B-A3B

The result is saved in results/ and follows the format in schemas.py.
"""

import argparse
import json
from datetime import datetime
from pathlib import Path

from agent.answerability import check_answerability
from agent.llm import DEFAULT_MODEL

VERSION = Path("VERSION").read_text(encoding="utf-8").strip()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("question", help="the biological question, in quotes")
    parser.add_argument("candidates", nargs="+", help="one or more GEO accessions")
    parser.add_argument("--model", default=DEFAULT_MODEL)
    args = parser.parse_args()

    result = check_answerability(args.question, args.candidates, model=args.model)
    result["model"] = args.model
    result["check_version"] = VERSION

    Path("results").mkdir(exist_ok=True)
    out = Path("results") / f"result_{datetime.now():%Y%m%d_%H%M%S}.json"
    out.write_text(json.dumps(result, indent=2, default=str), encoding="utf-8")
    print(f"Verdict: {result['verdict']}  ->  saved to {out}")


if __name__ == "__main__":
    main()

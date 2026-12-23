"""Query rewriting (#39, ISC-12): turn a short food name, often Vietnamese, into a
USDA-style English name, so retrieval can match the English half of the corpus.

Local model via Ollama (llama3.1), temperature 0 so the same query gives the same rewrite.

Demo:
    uv run python -m app.foods.rewrite "cơm trắng" "mỡ heo" "bún"
"""

import sys

import httpx

from app.foods.embed import OLLAMA_URL

MODEL = "llama3.1"
SYSTEM = (
    "You translate a food name (often Vietnamese, sometimes misspelled) into one "
    "USDA FoodData Central style English name: main food first, then form and "
    "cooking state, comma-separated. Reply with exactly one line, English only. "
    "The input may have typos or missing diacritics: if a word is not a real food "
    "word, assume a typo and pick the closest common Vietnamese food word "
    "(one or two letters off, or a neighbouring key)."
)
# Few-shot examples. None of these foods is in data/retrieval_v0.1.jsonl, so the
# examples teach the format without leaking eval answers.
EXAMPLES = [
    ("khoai tây chiên", "Potato, french fries"),
    ("cá thu kho", "Fish, mackerel, cooked"),
    ("rau cải xanh luộc", "Mustard greens, cooked, boiled"),
    ("sữa chua không đường", "Yogurt, plain"),
    ("thjt vjt quay", "Duck, roasted"),  # typo: thịt vịt
    ("cá hồu nướng", "Fish, salmon, cooked"),  # typo: cá hồi
]


def rewrite(query: str) -> str:
    messages = [{"role": "system", "content": SYSTEM}]
    for vi, en in EXAMPLES:
        messages += [
            {"role": "user", "content": vi},
            {"role": "assistant", "content": en},
        ]
    messages.append({"role": "user", "content": query})
    resp = httpx.post(
        f"{OLLAMA_URL}/api/chat",
        json={
            "model": MODEL,
            "messages": messages,
            "stream": False,
            "options": {"temperature": 0},
        },
        timeout=120,
    )
    resp.raise_for_status()
    text = resp.json()["message"]["content"].strip()
    return text.splitlines()[0].strip().strip('"')  # first line only


if __name__ == "__main__":
    for q in sys.argv[1:] or ["cơm trắng", "mỡ heo", "bún"]:
        print(f"{q!r} → {rewrite(q)!r}")

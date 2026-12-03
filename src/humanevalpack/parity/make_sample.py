"""Pick the stratified ~10% parity sample (fixed seed).

Problems whose upstream declaration is repaired by the adapter (Go/10, Go/32,
Go/38, Go/50, CPP/38) and excluded problems (Go/95, Rust/32) are left out, so
both sides grade identical upstream data.
"""
import json
import random

SEED = 20261201
PER_LANG = 16  # 5 x 16 = 80 tasks (~9.8% of 818)
LANGS = ["js", "java", "go", "cpp", "rust"]
SKIP = {"go-10", "go-32", "go-38", "go-50", "cpp-38", "go-95", "rust-32"}

rng = random.Random(SEED)
sample = {}
for lang in LANGS:
    pool = [n for n in range(164) if f"{lang}-{n}" not in SKIP]
    sample[lang] = sorted(rng.sample(pool, PER_LANG))
tasks = [f"{lang}-{n}" for lang in LANGS for n in sample[lang]]
json.dump({"seed": SEED, "per_language": PER_LANG, "tasks": tasks}, open("parity_sample.json", "w"), indent=1)
print(len(tasks), tasks)

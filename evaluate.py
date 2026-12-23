"""Usage: python evaluate.py labels.csv > results.json"""
import argparse
import asyncio
import csv
import json
from collections import Counter

from backend.main import Validator


async def evaluate(path):
    with open(path, encoding="utf-8-sig", newline="") as stream:
        rows = list(csv.DictReader(stream))
    if not rows or any(not row.get("url") or row.get("label") not in
                       {"Active", "Expired", "Unverified"} for row in rows):
        raise SystemExit("Expected url,label with Active, Expired or Unverified")
    engine = Validator()
    results = []
    for offset in range(0, len(rows), 5):
        batch = rows[offset:offset+5]
        checked = await engine.batch([row["url"] for row in batch])
        index = {r["url"]: r for r in checked}
        for row in batch:
            results.append(dict(index[row["url"]], manual_label=row["label"]))
        if offset + 5 < len(rows):
            await asyncio.sleep(2)
    pairs = Counter(f"{r['manual_label']} -> {r['status']}" for r in results)
    print(json.dumps({"manual_to_predicted": pairs, "results": results}, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("labels")
    asyncio.run(evaluate(parser.parse_args().labels))

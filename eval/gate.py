"""CI gate: recompute the metrics from the committed predictions and refuse a regression.

Runs without an API key, so every push is checked against the numbers in the repo.
Thresholds live in eval/gate.json; raise them when a change earns it.
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from eval.score import score_set, flag_stats

def main():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    gate = json.load(open(os.path.join(root, "eval", "gate.json"), encoding="utf-8"))
    truths = [json.loads(l) for l in open(os.path.join(root, "data", "ground_truth.jsonl"), encoding="utf-8")]
    failures = []
    for name, limits in gate.items():
        path = os.path.join(root, "eval", "results", f"{name}.jsonl")
        if not os.path.exists(path):
            print(f"skip {name}: no predictions"); continue
        preds = [json.loads(l) for l in open(path, encoding="utf-8")]
        r = score_set(preds, truths)
        for field, floor in limits.items():
            got = r["fields"].get(field)
            if got is None: continue
            ok = got >= floor
            print(f"{'PASS' if ok else 'FAIL'} {name}.{field}: {got:.3f} (floor {floor})")
            if not ok: failures.append(f"{name}.{field} {got:.3f} < {floor}")
    if failures:
        print("\nGATE FAILED:\n  " + "\n  ".join(failures)); sys.exit(1)
    print("\nGATE PASSED")

if __name__ == "__main__":
    main()

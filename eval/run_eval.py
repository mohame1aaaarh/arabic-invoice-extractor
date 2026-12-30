"""Run an extraction config over the reference set and write predictions + metrics."""
import argparse, json, os, sys, time
from concurrent.futures import ThreadPoolExecutor, as_completed
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from extract.pipeline import extract
from eval.score import score_set, flag_stats

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default="vlm")
    ap.add_argument("--provider", default=None, help="e.g. gemini:gemini-flash-lite-latest")
    ap.add_argument("--limit", type=int, default=None)
    ap.add_argument("--concurrency", type=int, default=6)
    ap.add_argument("--outdir", default="eval/results")
    args = ap.parse_args()

    truths = [json.loads(l) for l in open("data/ground_truth.jsonl", encoding="utf-8")]
    if args.limit: truths = truths[:args.limit]
    os.makedirs(args.outdir, exist_ok=True)
    tag = args.config if not args.provider else f"{args.config}__{args.provider.replace(':', '_')}"
    path = os.path.join(args.outdir, f"{tag}.jsonl")
    done = set()
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            for line in fh:
                try: done.add(json.loads(line)["id"])
                except Exception: pass
    todo = [t for t in truths if t["id"] not in done]
    print(f"  {args.config}: {len(done)} already done, {len(todo)} to go", flush=True)
    preds, failures = [], []
    t0 = time.time()
    import threading
    lock = threading.Lock()
    out_fh = open(path, "a", encoding="utf-8")
    with ThreadPoolExecutor(max_workers=args.concurrency) as ex:
        futs = {ex.submit(extract, t["file"], args.config, t["id"], args.provider): t for t in todo}
        for i, f in enumerate(as_completed(futs), 1):
            t = futs[f]
            try:
                p = f.result()
                preds.append(p)
                with lock:
                    out_fh.write(json.dumps(p, ensure_ascii=False) + "\n"); out_fh.flush()
            except Exception as e:
                failures.append({"id": t["id"], "error": f"{type(e).__name__}: {e}"})
            if i % 10 == 0:
                print(f"  {args.config}: {i}/{len(todo)} done in {time.time()-t0:.0f}s", flush=True)
    out_fh.close()
    allp = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            try: allp.append(json.loads(line))
            except Exception: pass
    by_id = {p["id"]: p for p in allp}
    preds = [by_id[t["id"]] for t in truths if t["id"] in by_id]
    report = score_set(preds, truths)
    report["flags"] = flag_stats(preds, truths)
    report["failures"] = failures
    report["config"] = args.config
    report["wall_clock_s"] = round(time.time() - t0, 1)
    report["provider"] = args.provider or "default"
    report["cost_per_invoice_usd"] = round(sum(p.get("cost_usd", 0) for p in preds) / max(len(preds), 1), 6)
    with open(os.path.join(args.outdir, f"{tag}.metrics.json"), "w", encoding="utf-8") as fh:
        json.dump(report, fh, ensure_ascii=False, indent=2)
    print(json.dumps({k: v for k, v in report.items() if k != "rows"}, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()

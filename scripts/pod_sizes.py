"""Measure live Pod JSON sizes and optionally pad synthetic perf Pods."""

import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import subprocess
from urllib.parse import urlencode

SELECTOR = "app.kubernetes.io/name=kwok-perf"
ANNOTATION = "perf.kubex.ai/padding"


def kubectl(*args):
    return subprocess.check_output(["kubectl", "--request-timeout=60s", *args])


def pods(selector=None):
    params = {"limit": 250}
    if selector:
        params["labelSelector"] = selector
    while True:
        page = json.loads(kubectl("get", "--raw", "/api/v1/pods?" + urlencode(params)))
        yield from page["items"]
        token = page["metadata"].get("continue")
        if not token:
            return
        params["continue"] = token


def compact(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def stats(sizes):
    sizes = sorted(sizes)
    count = len(sizes)
    total = sum(sizes)
    return {
        "count": count, "total_bytes": total,
        "mean_bytes": total / count if count else None,
        **{f"p{p}_bytes": sizes[math.ceil(count * p / 100) - 1] if count else None
           for p in (50, 95, 99)},
        "max_bytes": sizes[-1] if count else None,
    }


def measure(padding):
    groups = {name: {"with_managed_fields": [], "without_managed_fields": []}
              for name in ("cluster", "synthetic")}
    for pod in pods():
        meta = pod["metadata"]
        with_fields = len(compact(pod).encode("utf-8"))
        stripped = {**pod, "metadata": {k: v for k, v in meta.items() if k != "managedFields"}}
        without_fields = len(compact(stripped).encode("utf-8"))
        scopes = ["cluster"]
        if meta.get("labels", {}).get("app.kubernetes.io/name") == "kwok-perf":
            scopes.append("synthetic")
            if len(meta.get("annotations", {}).get(ANNOTATION, "")) != padding:
                raise RuntimeError(f"Unexpected padding on {meta['namespace']}/{meta['name']}")
        for scope in scopes:
            groups[scope]["with_managed_fields"].append(with_fields)
            groups[scope]["without_managed_fields"].append(without_fields)
    if not groups["synthetic"]["with_managed_fields"]:
        raise RuntimeError("No synthetic perf Pods found")
    return {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "padding_bytes": padding,
        **{scope: {key: stats(values) for key, values in variants.items()}
           for scope, variants in groups.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--padding-bytes", type=int, choices=(0, 8192, 32768), default=0)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if args.padding_bytes and not args.verify_only:
        patch = compact({"metadata": {"annotations": {ANNOTATION: "x" * args.padding_bytes}}})
        targets = [(p["metadata"]["namespace"], p["metadata"]["name"]) for p in pods(SELECTOR)]
        with ThreadPoolExecutor(max_workers=8) as pool:
            for _ in pool.map(lambda ref: kubectl(
                "patch", "pod", ref[1], "-n", ref[0], "--type=merge", "-p", patch, "-o", "name"
            ), targets):
                pass
    report = measure(args.padding_bytes)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report))


if __name__ == "__main__":
    main()

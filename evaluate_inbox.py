"""Run the expanded fictional inbox with one local model at a time."""

import argparse
import json
import platform
from datetime import datetime
from pathlib import Path
from time import perf_counter_ns, sleep

from benchmark import load
from model_benchmark import AT, digest
from model_inbox import (EXPLICIT_SYSTEM, LOCAL_MODELS, NUEXTRACT, NU_TEMPLATE, OPTIONS,
                         SCHEMA, local_api, model_info, propose)


def collect(model, output):
    if output.exists():
        raise FileExistsError(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    threads = load("expanded-inbox.jsonl")
    if any(datetime.fromisoformat(m["received_at"]) > AT
           for thread in threads.values() for m in thread["messages"]):
        raise ValueError("Message arrives after check time")
    info = model_info(model)
    if any(m["digest"] != info["digest"] for m in local_api("ps")["models"]):
        raise RuntimeError("Another model is loaded. Run each model in isolation.")
    header = dict(**info, python=platform.python_version(), options=OPTIONS,
                  check_at=AT.isoformat(), threads_sha256=digest(threads),
                  prompt_sha256=digest([EXPLICIT_SYSTEM, SCHEMA]))
    if model == NUEXTRACT:
        header["template_sha256"] = digest(NU_TEMPLATE)
    try:
        warm = propose(load("inbox.jsonl")["t04"], model=model)
        if warm.proposal is None:
            raise RuntimeError(f"Warmup failed for {model}: {warm.review}")
        resident, = local_api("ps")["models"]
        if resident["digest"] != info["digest"]:
            raise ValueError("Unexpected model loaded")
        header.update(loaded_bytes=resident["size"], gpu_bytes=resident["size_vram"])
        with output.open("x", encoding="utf-8") as dest:
            print(json.dumps(header), file=dest, flush=True)
            print(f"{model} warmed up", flush=True)
            for index, (key, thread) in enumerate(threads.items(), 1):
                start = perf_counter_ns()
                result = propose(thread, model=model)
                ms = round((perf_counter_ns() - start) / 1_000_000, 4)
                row = dict(id=key, ms=ms, tokens_in=result.tokens_in, tokens_out=result.tokens_out,
                           proposal=result.proposal, review=result.review)
                print(json.dumps(row), file=dest, flush=True)
                if index % 10 == 0:
                    print(f"{model} {index}/{len(threads)}", flush=True)
    finally:
        local_api("generate", {"model": model, "keep_alive": 0})
        for _ in range(30):
            if not local_api("ps")["models"]:
                break
            sleep(0.5)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model", choices=LOCAL_MODELS)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    collect(args.model, args.output)

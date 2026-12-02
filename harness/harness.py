#!/usr/bin/env python3
"""Safe House — Ember measurement harness (day 1).

Runs the fixed set of authorized clips through the cascade and emits:
  - results/trace.jsonl   (one JSON object per call/stage; proof of spend)
  - results/metrics.md    (cost per verified event, FP/FN, budget status)

Modes:
  --mode dry-run   (default) No network. The verifier returns a verdict
                   explicitly marked SIMULATED. Plumbing, custody, frame
                   extraction, trace writing and budget math are all real;
                   FP/FN are NOT measured in this mode and metrics.md says so.
  --mode live      Requires EMBER_API_KEY in the environment AND a pricing
                   file (see pricing.example.json). Refuses to run without
                   both, so no call can happen at an unknown price.

Budget guard (hard cap $10, per the Ember rules):
  - warn at $7.00 spent, hard stop at $9.50: the run refuses any further
    verifier call once spent >= $9.50. A call whose cost cannot be computed
    from the API response also stops the run (fail-safe: unknown cost under
    a hard cap is a stop, not a guess).

Local gate: Frigate is the local detector (Nov 2026 build). If a Frigate
events export is passed with --frigate-events, clips Frigate already
discarded are counted as locally discarded and never reach the verifier.
If no export is given, the gate is reported as NOT CONNECTED and every
clip goes to the verifier as a candidate; the local-discard % is then
reported as "not measured", never faked.

Custody: every clip's SHA-256 is verified against the manifest before it
runs. A mismatch skips the clip and is recorded in the trace.

Only the Python standard library is used. ffmpeg/ffprobe are required
for frame extraction (6 frames per clip, as in the Oct 31 2026 run).
The API key is read from the environment only; it is never written to
the trace, the metrics, or the repo.
"""

import argparse
import datetime
import hashlib
import json
import os
import subprocess
import sys

WARN_USD = 7.00
HARD_STOP_USD = 9.50
DEFAULT_FRAMES = 6


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", path],
        capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def extract_frames(clip_path, frames_dir, n_frames):
    """Extract n evenly spaced frames as JPEGs. Returns list of paths."""
    os.makedirs(frames_dir, exist_ok=True)
    duration = probe_duration(clip_path)
    paths = []
    for i in range(n_frames):
        t = duration * (i + 0.5) / n_frames
        out = os.path.join(frames_dir, "frame_%02d.jpg" % (i + 1))
        subprocess.run(
            ["ffmpeg", "-v", "error", "-y", "-ss", str(round(t, 3)),
             "-i", clip_path, "-frames:v", "1", out],
            check=True)
        paths.append(out)
    return paths


class BudgetGuard:
    """Sums known costs from the trace; refuses calls past the hard stop."""

    def __init__(self, trace_path):
        self.trace_path = trace_path
        self.spent = 0.0
        self.unpriced_calls = 0
        if os.path.exists(trace_path):
            with open(trace_path) as f:
                for line in f:
                    try:
                        e = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if e.get("cost_usd") is None and e.get("stage") == "verify":
                        self.unpriced_calls += 1
                    elif isinstance(e.get("cost_usd"), (int, float)):
                        self.spent += e["cost_usd"]

    def check_before_call(self):
        if self.unpriced_calls:
            return (False, "STOP: %d earlier call(s) have unknown cost; "
                    "resolve pricing/usage reporting before spending more."
                    % self.unpriced_calls)
        if self.spent >= HARD_STOP_USD:
            return (False, "STOP: $%.2f already spent (>= $%.2f hard stop)."
                    % (self.spent, HARD_STOP_USD))
        if self.spent >= WARN_USD:
            print("WARNING: $%.2f spent, past the $%.2f warning line."
                  % (self.spent, WARN_USD), file=sys.stderr)
        return (True, "")


def load_json(path):
    with open(path) as f:
        return json.load(f)


def verify_dry_run(clip_name):
    """Simulated verifier. Marks the verdict SIMULATED; measures nothing."""
    return {"verdict": "SIMULATED", "confidence": None,
            "facts": ["dry-run: no model was called"],
            "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0,
            "simulated": True}


def verify_live(clip_name, frame_paths, api_key, pricing):
    """Live verifier against the Meta Model API (wired 2026-11-27).

    Every wire detail comes from the official dev.meta.ai docs, read
    2026-11-27 — nothing guessed:
    - Endpoint: POST https://api.meta.ai/v1/responses (Responses API),
      Authorization: Bearer <key>. Base URL per the official quickstart.
    - Model: muse-ember-1.0 (official Muse Ember page: input = text,
      image, video, audio, PDF — frames ARE accepted).
    - Images: `input_image` content blocks whose `image_url` is a plain
      string — a public URL or a base64 `data:` URL (official media
      understanding page). Frames go inline as data URLs; nothing is
      hosted anywhere.
    - Verdict text: output[] -> message -> content[] -> `output_text`.
    - Usage: `usage.input_tokens` / `usage.output_tokens`.
    - store: false — single-shot verification keeps no server-side copy.
    If usage is missing from the response, cost is None and the budget
    guard stops the run (fail-safe under the $10 hard cap).
    """
    import base64
    import urllib.error
    import urllib.request

    endpoint = pricing.get("endpoint") or "https://api.meta.ai/v1/responses"
    model = pricing.get("model") or "muse-ember-1.0"

    prompt_path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "verifier_prompt.txt")
    with open(prompt_path) as f:
        prompt = f.read().replace(
            "N frames", "%d frames" % len(frame_paths))

    content = [{
        "type": "input_text",
        "text": ("Clip under verification: %s. The %d frames below are "
                 "evenly spaced samples from this single clip, in order."
                 % (clip_name, len(frame_paths))),
    }]
    for p in frame_paths:
        with open(p, "rb") as f:
            b64 = base64.b64encode(f.read()).decode("ascii")
        content.append({"type": "input_image",
                        "image_url": "data:image/jpeg;base64," + b64})

    body = {
        "model": model,
        "store": False,
        "input": [
            {"role": "developer",
             "content": [{"type": "input_text", "text": prompt}]},
            {"role": "user", "content": content},
        ],
    }
    req = urllib.request.Request(
        endpoint, data=json.dumps(body).encode("utf-8"), method="POST")
    req.add_header("Authorization", "Bearer " + api_key)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:500]
        raise RuntimeError("Meta Model API HTTP %d: %s" % (e.code, detail))

    text = None
    for item in data.get("output", []):
        if item.get("type") == "message":
            for block in item.get("content", []):
                if block.get("type") == "output_text":
                    text = block.get("text")
    if text is None:
        raise RuntimeError("No output_text in API response: %s"
                           % json.dumps(data)[:500])
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        if t.startswith("json"):
            t = t[4:]
        t = t.strip()
    verdict_obj = json.loads(t)

    usage = data.get("usage") or {}
    tokens_in = usage.get("input_tokens")
    tokens_out = usage.get("output_tokens")
    cost = None
    if tokens_in is not None and tokens_out is not None:
        cost = (tokens_in / 1000.0 * pricing["usd_per_1k_input_tokens"]
                + tokens_out / 1000.0 * pricing["usd_per_1k_output_tokens"])
    return {"verdict": verdict_obj.get("verdict"),
            "confidence": verdict_obj.get("confidence"),
            "facts": verdict_obj.get("facts", []),
            "tokens_in": tokens_in, "tokens_out": tokens_out,
            "cost_usd": cost, "simulated": False}


def main():
    ap = argparse.ArgumentParser(description="Safe House Ember harness")
    ap.add_argument("--manifest", required=True,
                    help="clips.json manifest (file, sha256, expected label)")
    ap.add_argument("--out-dir", default="results")
    ap.add_argument("--mode", choices=["dry-run", "live"], default="dry-run")
    ap.add_argument("--frames", type=int, default=DEFAULT_FRAMES)
    ap.add_argument("--frigate-events", default=None,
                    help="optional Frigate events export JSON")
    ap.add_argument("--pricing", default=None,
                    help="pricing JSON (live mode only)")
    args = ap.parse_args()

    run_id = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    os.makedirs(args.out_dir, exist_ok=True)
    trace_path = os.path.join(args.out_dir, "trace.jsonl")
    metrics_path = os.path.join(args.out_dir, "metrics.md")

    manifest = load_json(args.manifest)
    frigate = load_json(args.frigate_events) if args.frigate_events else {}
    pricing = load_json(args.pricing) if args.pricing else None
    api_key = os.environ.get("EMBER_API_KEY")

    if args.mode == "live":
        if not api_key:
            print("ERROR: live mode needs EMBER_API_KEY in the environment.",
                  file=sys.stderr)
            return 2
        if not pricing or not pricing.get("usd_per_1k_input_tokens"):
            print("ERROR: live mode needs a pricing file with per-token "
                  "prices (see pricing.example.json). Refusing to call at "
                  "an unknown price under a $10 hard cap.", file=sys.stderr)
            return 2

    guard = BudgetGuard(trace_path)
    trace = open(trace_path, "a")

    def log(entry):
        entry["run_id"] = run_id
        entry["ts"] = datetime.datetime.now(
            datetime.timezone.utc).isoformat()
        trace.write(json.dumps(entry) + "\n")
        trace.flush()

    stats = {"total": 0, "ran": 0, "custody_failed": 0,
             "local_discarded": 0, "verified": 0, "calls": 0,
             "tokens_in": 0, "tokens_out": 0, "cost_usd": 0.0,
             "tp": 0, "fp": 0, "fn": 0, "tn": 0}
    gate_connected = bool(frigate)

    for clip in manifest.get("clips", []):
        stats["total"] += 1
        name = clip["file"]
        path = clip.get("path", name)
        if not os.path.exists(path):
            print("SKIP %s: file not found at %s" % (name, path))
            log({"clip": name, "stage": "missing_file", "error": "not found"})
            continue
        actual = sha256_file(path)
        if actual.lower() != clip["sha256"].lower():
            print("SKIP %s: SHA-256 mismatch (custody failed)" % name)
            stats["custody_failed"] += 1
            log({"clip": name, "stage": "custody_failed",
                 "sha256_expected": clip["sha256"],
                 "sha256_actual": actual})
            continue
        log({"clip": name, "stage": "custody_ok", "sha256": actual})

        gate = frigate.get(name)
        if gate and gate.get("discarded"):
            stats["local_discarded"] += 1
            log({"clip": name, "stage": "local_gate",
                 "decision": "discarded",
                 "local_score": gate.get("score")})
            continue
        log({"clip": name, "stage": "local_gate",
             "decision": "candidate",
             "local_score": gate.get("score") if gate else None})

        frames_dir = os.path.join(args.out_dir, "frames",
                                  os.path.splitext(name)[0])
        try:
            frame_paths = extract_frames(path, frames_dir, args.frames)
        except (subprocess.CalledProcessError, ValueError, FileNotFoundError) as e:
            print("SKIP %s: frame extraction failed: %s" % (name, e))
            log({"clip": name, "stage": "frames_failed", "error": str(e)})
            continue

        ok, why = guard.check_before_call()
        if not ok:
            print(why, file=sys.stderr)
            log({"clip": name, "stage": "budget_stop", "error": why})
            break

        if args.mode == "dry-run":
            result = verify_dry_run(name)
        else:
            try:
                result = verify_live(name, frame_paths, api_key, pricing)
            except (NotImplementedError, RuntimeError) as e:
                print("ERROR: %s" % e, file=sys.stderr)
                log({"clip": name, "stage": "verify_failed",
                     "error": str(e)})
                return 3

        stats["ran"] += 1
        stats["calls"] += 1
        stats["tokens_in"] += result.get("tokens_in") or 0
        stats["tokens_out"] += result.get("tokens_out") or 0
        if result.get("cost_usd") is not None:
            stats["cost_usd"] += result["cost_usd"]
            guard.spent += result["cost_usd"]
        else:
            guard.unpriced_calls += 1
        log({"clip": name, "stage": "verify",
             "verdict": result.get("verdict"),
             "confidence": result.get("confidence"),
             "facts": result.get("facts"),
             "tokens_in": result.get("tokens_in"),
             "tokens_out": result.get("tokens_out"),
             "cost_usd": result.get("cost_usd"),
             "simulated": result.get("simulated", False)})

        if args.mode == "live":
            stats["verified"] += 1
            expected = clip.get("expected")
            verdict = result.get("verdict")
            is_event = verdict not in (None, "non_event", "no_event")
            if expected in ("non_event", "no_event"):
                if is_event:
                    stats["fp"] += 1
                else:
                    stats["tn"] += 1
            elif expected:
                if is_event:
                    stats["tp"] += 1
                else:
                    stats["fn"] += 1

        if guard.spent >= HARD_STOP_USD:
            print("STOP: $%.2f spent, hard stop $%.2f reached."
                  % (guard.spent, HARD_STOP_USD), file=sys.stderr)
            break

    trace.close()
    write_metrics(metrics_path, run_id, args.mode, stats, gate_connected,
                  guard.spent)
    print("Run %s done: %d/%d clips ran, $%.4f spent, "
          "metrics in %s" % (run_id, stats["ran"], stats["total"],
                             stats["cost_usd"], metrics_path))
    return 0


def write_metrics(path, run_id, mode, s, gate_connected, spent):
    lines = []
    lines.append("# Safe House Ember — metrics (run %s)" % run_id)
    lines.append("")
    lines.append("- Mode: **%s**" % mode)
    if mode == "dry-run":
        lines.append("- **SIMULATED RUN — FP/FN not measured.** No model was "
                     "called; verdicts are placeholders. The official "
                     "numbers come only from a live run on Ember.")
    lines.append("- Clips in manifest: %d; ran: %d; custody failures: %d"
                 % (s["total"], s["ran"], s["custody_failed"]))
    if gate_connected:
        total = max(s["total"], 1)
        lines.append("- Locally discarded by Frigate: %d (%.1f%% of clips)"
                     % (s["local_discarded"],
                        100.0 * s["local_discarded"] / total))
    else:
        lines.append("- Local gate: NOT CONNECTED (no Frigate export given) "
                     "— local-discard %% not measured, not assumed.")
    lines.append("- Verifier calls: %d; tokens in/out: %d / %d"
                 % (s["calls"], s["tokens_in"], s["tokens_out"]))
    lines.append("- Total spend: **$%.4f** (warn $%.2f, hard stop $%.2f)"
                 % (spent, WARN_USD, HARD_STOP_USD))
    if s["calls"]:
        lines.append("- Cost per verified event: $%.4f"
                     % (s["cost_usd"] / s["calls"]))
    if mode == "live":
        lines.append("")
        lines.append("## Confusion (live only)")
        lines.append("")
        lines.append("|  | Predicted event | Predicted non-event |")
        lines.append("|---|---|---|")
        lines.append("| Expected event | TP %d | FN %d |"
                     % (s["tp"], s["fn"]))
        lines.append("| Expected non-event | FP %d | TN %d |"
                     % (s["fp"], s["tn"]))
    with open(path, "w") as f:
        f.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())

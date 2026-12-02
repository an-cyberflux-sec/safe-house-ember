# Safe House Ember — measurement harness (day 1)

The judge piece of the Muse Ember Hackathon build (plan:
`../Ember-Build-Plan-2026-11-24.md`). It runs the fixed set of authorized
clips through the cascade and emits the numbers the project is judged on:
**cost per verified event, FP/FN, total spend vs the $10 cap** — plus the
prompt/token trace that is itself a delivery artifact.

## Judge path (3 commands)

1. Clone the new public repo `safe-house-ember` (this folder becomes its
   `harness/`).
2. `./run.sh --manifest clips.json` → dry-run; regenerates
   `results/metrics.md` + `results/trace.jsonl`.
3. The judge compares: cost/verified event, % discarded locally, FP/FN,
   total spend ≤ $10.

## What is real already

- **Custody:** every clip's SHA-256 is verified against the manifest before
  it runs; a mismatch skips the clip and is logged.
- **Frames:** 6 evenly spaced frames per clip via ffmpeg (same count as the
  Oct 31 2026 run, where 6 frames were judged).
- **Trace:** one JSON object per stage/call in `results/trace.jsonl`
  (timestamp, clip, stage, tokens in/out, cost, verdict) — the proof of
  spend.
- **Budget guard:** warns at $7.00 spent, hard-stops at $9.50, and stops
  the run if a call's cost cannot be computed (fail-safe under a hard cap).
- **Dry-run mode (default):** no network. The verifier returns a verdict
  marked `SIMULATED`; plumbing, custody, frames, trace and budget math are
  all exercised, and `metrics.md` states plainly that FP/FN are **not
  measured** in this mode. Nothing in a dry-run may be presented as a
  measured result.

## Live verifier — WIRED 2026-11-27 (smoke test pending)

- **Live verifier** (`verify_live` in `harness.py`): wired from the
  official dev.meta.ai docs (quickstart, Responses API, Muse Ember
  model page, pricing page, media-understanding page) — endpoint
  `POST https://api.meta.ai/v1/responses`, model `muse-ember-1.0`,
  frames as `input_image` base64 data URLs (Ember accepts image input),
  usage at `usage.input_tokens` / `usage.output_tokens`, `store: false`.
  Verified here against a local mock server: request shape, verdict
  parsing and cost math all pass; live mode without a key still refuses
  (exit 2). `pricing.json` is filled with the official prices. What
  remains is the **smoke test on the studies laptop** with the real key
  (Bitwarden) on the one authorized clip — that run also reveals the
  real per-frame token count.
- **Local gate:** Frigate is the local detector (Nov 2026 build). Pass a
  Frigate events export with `--frigate-events` to count real local
  discards. Without it, the gate is reported as NOT CONNECTED and the
  local-discard % as "not measured" — never assumed or faked.
- **Clips:** the manifest's real home is the studies laptop, next to the
  clips (`C:\Users\User\safehouse-tests\`). `clips.example.json` carries
  the one authorized clip from the Nov build
  (`safehouse-test-20261028.MOV`, SHA-256 `D8154A76…D330`) as the worked
  example; the file itself is not in this folder.

## Run it

```sh
# Dry-run (safe, no network, no spend)
./run.sh --manifest clips.json

# With the Frigate gate connected
./run.sh --manifest clips.json --frigate-events frigate-events.json

# Live (only after the key + pricing are filled in)
export EMBER_API_KEY='...'        # from Bitwarden, never in a file
./run.sh --manifest clips.json --mode live --pricing pricing.json
```

Requirements: Python 3 (stdlib only) + `ffmpeg`/`ffprobe`.

## Wiring live mode (checklist — updated 2026-11-27)

1. ~~Fill `pricing.json` from the official docs~~ **DONE 2026-11-27.**
2. ~~Implement `verify_live` and delete the guard~~ **DONE 2026-11-27**
   (mock-tested locally; budget guard untouched).
3. Key → Bitwarden → `EMBER_API_KEY` env var on the studies laptop.
   (PowerShell: `$env:EMBER_API_KEY = '<paste from Bitwarden>'` — paste
   only, never in chat, never in a file.)
4. Smoke test: `py harness.py --manifest clips.json --mode live
   --pricing pricing.json` with `clips.json` holding ONLY the authorized
   clip → 1 real call; read the real tokens/cost in `results/trace.jsonl`.
5. Run the full clip set → first real metrics table (target: Nov 27).

## Out of scope (per the build plan)

Mobile app, real WhatsApp alerts (alerts are logged/simulated and
declared as such in the README), new cameras, pretty UI, multi-model.

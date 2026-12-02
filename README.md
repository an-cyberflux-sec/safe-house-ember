# Safe House Vision & Response — Muse Ember Hackathon

Safe House Vision & Response turns existing security cameras into a measured,
evidence-grade alert system. A local detector running on the owner's own
offline hardware watches the stream and is designed to discard the large
majority of events locally (shadows, animals, weather, passing headlights).
Only candidate events are sent — as structured text, never raw video — to
Muse Ember for verification. Verified events trigger graduated alerts
(log → notify → escalate), and the evidence is preserved with SHA-256 hashing
from the moment of capture, maintaining chain of custody so it stays
auditable.

Ethics by design: the system evaluates observable facts only, declares its
uncertainty, and never classifies people as dangerous by appearance,
clothing, or bags.

## What this build measures

The build ships with a measurement harness that publishes the numbers that
decide whether this architecture is viable in the real world: cost per
verified event, local discard rate, and false-positive / false-negative rates
on a fixed set of authorized clips, all under the $10 API budget.

Results from the official live run (2026-12-02, run `20261202T165945Z`,
from `harness/results/metrics.md`):

- Cost per verified event: **$0.0028** (one live call; 24,758 tokens in /
  724 out)
- Local discard rate: **not measured** — the local gate (Frigate) was not
  connected in this run, so no discard rate is claimed. The ~99% figure is
  a design target, not a result.
- False positives / false negatives on the fixed clip set: **0 / 0**
  (set of 1 authorized clip; TP 1 — verdict `package_delivery`,
  confidence 0.95)
- Total hackathon spend: **$0.0028 of $10** — budget guard warns at $7.00,
  hard-stops at $9.50

If any number is bad, it is reported as measured. The harness exists to
measure, not to sell.

## How it works

The submitted project is built on Meta's Muse Ember model through the Meta
Model API. Ember is the verification stage of a cascaded inference pipeline:
a local detector on my own hardware produces structured event records
(object labels, confidence, zone, duration, timestamps), and only those
candidate records are sent to Ember. Ember reasons over that text — never
raw frames — and returns a verdict, an alert level, and a human-readable
summary. Every API call is logged in a JSONL trace (timestamp, clip, stage,
tokens in/out, cost, verdict), guarded by a hard budget cap that refuses
further calls before the $10 credit limit.

## Judge path (reproduce the numbers)

Requirements: Python 3 (stdlib only) + `ffmpeg`/`ffprobe`.

```sh
git clone https://github.com/an-cyberflux-sec/safe-house-ember.git
cd safe-house-ember
./harness/run.sh --manifest clips.json   # dry-run, $0, no network
```

Live run (needs `EMBER_API_KEY` in the environment, never committed):

```sh
export EMBER_API_KEY='<from your own Meta Model API account>'
./harness/run.sh --manifest clips.json --mode live --pricing pricing.json
```

Either run regenerates `harness/results/metrics.md` +
`harness/results/trace.jsonl`. The committed `harness/results/` files are
the official live run of 2026-12-02. Note: the authorized test clip itself
is not in this repo (only its SHA-256 in the manifest), so a live re-run
requires your own clip in the manifest.

> Paths are bare filenames (`clips.json`, not `harness/clips.json`):
> `run.sh` changes into `harness/` first, so a `harness/…` path fails
> with `FileNotFoundError` — verified by dry-run 2026-12-01.

What the harness guarantees:

- **Custody:** every clip's SHA-256 is verified against the manifest before
  it runs; a mismatch skips the clip and is logged as `custody_failed`.
- **Frames:** 6 evenly spaced frames per clip via ffmpeg.
- **Trace:** one JSON object per stage/call in `harness/results/trace.jsonl`.
- **Budget guard:** warns at $7.00, hard-stops at $9.50, and stops the run
  if a call's cost cannot be computed.
- **Dry-run mode (default):** no network. Verdicts are marked `SIMULATED`;
  FP/FN are reported as not measured. Nothing in a dry-run may be presented
  as a measured result.
- **Local gate:** Frigate is the local detector. Pass a Frigate events
  export with `--frigate-events` to count real local discards. Without it,
  the gate is reported as NOT CONNECTED and the local-discard % as
  "not measured" — never assumed or faked.

Live verifier: `POST https://api.meta.ai/v1/responses`, model
`muse-ember-1.0`, frames as `input_image` base64 data URLs, `store: false`.

## Demo video

3-minute demo video: [LINK — YouTube, added after recording].

## What this build does NOT do (honest limits)

- It does not classify people as dangerous by appearance, clothing, or bags.
- It does not trap, confront, or act alone; alerts are graduated and a human
  decides the response.
- In this build, alert delivery is logged/simulated and declared as such;
  automating delivery is a later iteration.
- The measured run covers one authorized clip. It validates the full
  pipeline end to end (custody → frames → live verification → trace →
  metrics); it is not a statistical benchmark.

## What is NOT committed here (validate local first)

- `EMBER_API_KEY` or any key, token, or credential — environment variable
  only, never in a file.
- The `.MOV` clips — only their SHA-256 in the manifest.
- Personal data of any kind.

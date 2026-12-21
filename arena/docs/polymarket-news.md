# Historical Polymarket forecasts with Pi

Arena asks Pi to predict a resolved binary market as of a fixed UTC cutoff.
The solver runs in a network-disabled Docker container. It sees the public
market brief and a frozen, searchable archive. The host keeps the official
resolution for scoring. You can run a development batch or let a Codex Judge improve Pi.
Neither workflow places trades or requires a wallet.

A correct direction earns 1. An incorrect, missing or invalid prediction
after a completed run earns 0. A failed or interrupted run is inconclusive.
Batch accuracy averages measured scores. Report coverage alongside accuracy.
The rationale and citations support review and do not affect the score.

Run the commands below from the repository root on Linux. The repository
includes the adapter, preparation tools and an [example experiment](../examples/polymarket.toml).
Supply your own market and news snapshots. If you already have a frozen release,
skip to [Configure the operator](#configure-the-operator).

## Prepare Pi

Use Python 3.11+ with SQLite FTS5, Git, Docker, Bash and Node.js 24 with npm 11.
Install the solver dependencies and prepare the pinned Pi 1.4.0 source tree.
Preparation needs network access. Keep the clean Git seed, its dedicated npm
cache, the operator files and run outputs in separate directories.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
pip install -e './arena[polymarket]'
bash arena/scripts/prepare_pi_seed.sh "$PWD/runs/pi"
export PI_SEED="$PWD/runs/pi/seed"
```

The [seed script](../scripts/prepare_pi_seed.sh) verifies the pinned source tree,
catalog and lockfile, then builds the CLI and records its version. Use a matching
Linux toolchain for preparation and evaluation so the cache contains the required
platform packages. The runner mounts only the dedicated npm cache read-only.

## Collect a market and historical news

Choose a market with a single resolved Yes or No winner. Use a market page
archived while it was open. Choose a cutoff before the result was known.
Create a directory per task under `runs/release`. The task ID is `pm-` followed by
the decimal market ID. Keep provenance such as page capture and actual resolution
time separately on the host.

```text
runs/release/
  pm-<market_id>/
    market.json
    resolution.json
    news/{news.py,news.sqlite,manifest.json}
```

In `market.json` include exactly `market_id` (a string), `condition_id`, `question`,
`rules`, `outcomes` (the array `["Yes", "No"]`), `scheduled_end` and `as_of`.
Use ISO 8601 timestamps with UTC offsets. Save the official response from
`https://clob.polymarket.com/markets/<condition_id>` as `resolution.json`.
Arena checks that the condition matches, the market is closed, and the two
token payouts agree with the winner.

Each Polymarket task fixes a UTC prediction time. A host process queries GNews
and, when `MC_API_KEY` is set, Media Cloud. It resolves Google News links using
`googlenewsdecoder`, looks up prior captures with Wayback and extracts text
with Trafilatura. The solver sees titles, excerpts and bodies from the same
archived versions. A missing capture produces no article. Current discovery
rankings can still influence which historical articles enter the dataset.

## Run the host service

From the repository root, use a dedicated host environment for the news SDKs.

```sh
python3.12 -m venv .venv-news
.venv-news/bin/pip install -e ./arena -r arena/src/rsi_arena/benchmarks/polymarket/requirements.txt
.venv-news/bin/rsi-arena polymarket-news serve \
  --start 2026-10-28 --as-of 2026-11-02T23:59:59Z \
  --cache runs/news-cache.sqlite --tools runs/news-tools --limit 10
```

The ready message lists the enabled sources. Set `MC_API_KEY` in the host
environment to enable Media Cloud. Add one or more `--mc-collection ID` options
to select collections. The candidate limit is per query and source. GNews
supports its date filter up to 100 candidates per request. The cache belongs to
one time window. A completed query can be replayed after restarting the service.
Source and archive errors are logged on the host and incomplete lookups can be retried.

Mount only `runs/news-tools` read-only at `/news` in the Linux Pi container, using
the same Unix user as the service. The existing Pi bash tool calls the Python
client over a Unix socket. This works with Docker's `--network=none` and requires
only Python 3.11 or newer inside the container.

```sh
python /news/news.py search 'Senate election polls'
python /news/news.py fetch 1
python /news/news.py search 'North Carolina' --from-date 2026-11-01 --to-date 2026-11-02
```

Search returns document IDs, titles, excerpts, publisher URLs, archive URLs and
capture times. The `captured_at` field is the archival capture time in UTC.
Use an ID from the search results for fetch. Dates may narrow the
host-configured window. The cache stores accepted documents and per-source
search hits. A provider key or an unarchived discovery headline is never copied
into a solver bundle.

## Freeze and replay

After collecting evidence, publish a snapshot while the host is running or after
it exits.

```sh
.venv-news/bin/rsi-arena polymarket-news freeze \
  --cache runs/news-cache.sqlite --output runs/frozen-news
```

Mount `runs/frozen-news` read-only at the same `/news` path for both harnesses.
The portable directory contains the client, a SQLite FTS5 index and a manifest
with the UTC window, document count and SHA-256 digests. Frozen search ranks
the collected archived titles and bodies locally with BM25. The solver can use
new queries and receives the original document IDs. Replaying this bundle
requires Python 3.11 or newer with SQLite FTS5 and works without the discovery service,
external network or credentials.

Run searches before freezing. On the host, for example, run
`python runs/news-tools/news.py search 'Senate election polls'` in another
terminal while the service is running. Each market needs at least one document.
Move its frozen bundle to `runs/release/pm-<market_id>/news` and use a fresh
cache and output path for each new time window. The snapshot bounds retrieved
evidence. A model may still know the outcome from pretraining.

## Configure the operator

Prepare a local image with Bash, GNU tar and coreutils, Node.js 24, npm 11 and
Python 3.11+ with FTS5 available as `python`. For example, build from a matching
Node image with Python and Git installed. Get the immutable ID using
`docker image inspect --format '{{.Id}}' IMAGE`. Save a local `runs/runtime.json`
using your image ID, OpenAI-compatible chat endpoint and model. Paths resolve
relative to this file.

```json
{
  "release_dir": "release",
  "npm_cache": "pi/npm-cache",
  "solver_image": "sha256:<64 lowercase hex digits>",
  "provider": "my-provider",
  "base_url": "https://provider.example/v1",
  "models": [{"id": "my-model", "name": "Forecast solver", "input": ["text"]}],
  "credential_env": "SOLVER_API_KEY",
  "timeout_sec": 1800
}
```

Set `SOLVER_API_KEY` in the host environment. Only the fixed provider relay uses
that key. Model metadata is public to the candidate, so keep credentials and
headers out of it. Optional settings include `docker_host` and the boolean
`enable_subagents`. The build and the solver each use the configured timeout.

## Seal and run the development set

Replace the example task IDs below with two or more prepared markets. The
[preparation script](../examples/polymarket_prepare.py) checks the inputs,
writes `roster.json` under the release and pins its digest in a new experiment.
Use a new release directory if inputs or membership change. Held-out task
identities stay in the operator roster. The experiment contains their count and digest.

```sh
export RUNTIME_JSON="$PWD/runs/runtime.json"
export BASELINE_RUN="$PWD/runs/baseline"
python arena/examples/polymarket_prepare.py --runtime-file "$RUNTIME_JSON" \
  --development pm-1001 pm-1002 --held-out pm-1003 \
  --model my-model --output runs/experiment.toml
rsi-arena launch --experiment-toml runs/experiment.toml \
  --workspace-root "$PI_SEED" --run-root "$BASELINE_RUN"
```

The generated command runs `rsi-arena a run-set --all --json` once over the
development set. The printed evaluation ID and evidence path locate the receipt.
Each task has its forecast, score, provenance, solver trace and artifact manifest.
Multi-task publications place these artifacts under the task ID. A rerun with
`launch --resume` checks the frozen runtime and re-executes the command.
Use a fresh run root to evaluate a different candidate.

## Open Learning with Pi

To let Codex inspect training questions and improve the solver, use the same
frozen release with a fresh configuration and run directory. This option writes
a Codex campaign cell and enables the [Open Learning profile](open-learning-codex.md).
Configure the Judge's authentication in the generated `[baseline.config]` before
launching. For example, add `auth_file = "~/.codex/auth.json"` for native Codex.
The solver uses the separate provider settings in the runtime JSON.

```sh
python arena/examples/polymarket_prepare.py --runtime-file "$RUNTIME_JSON" \
  --development pm-1001 pm-1002 --held-out pm-1003 \
  --model my-model --open-learning --output runs/learning.toml
# Configure the Judge in runs/learning.toml before launch.
rsi-arena baseline launch --baseline codex --experiment-toml runs/learning.toml \
  --workspace-root "$PI_SEED" --run-root runs/learning
rsi-arena held-out --run-root runs/learning --json
rsi-arena export-candidate --run-root runs/learning --output runs/winner
```

The held-out command compares the seed with the selected version on the same
private questions. The following review workflow is for the original batch run.


## Review and replay

The [Judge](../examples/polymarket_review.py) inspects measured development
forecasts, scores, traces and archived news. It edits a separate checkout
and produces `harness.diff`, `workspace/review.md`, `version.json` and a committed
`candidate/`. Both launch and review make model calls.

```sh
export JUDGE_DIR="$PWD/runs/judge"
python arena/examples/polymarket_review.py --all-development \
  --run "$BASELINE_RUN" --runtime-file "$RUNTIME_JSON" \
  --seed "$PI_SEED" --output "$JUDGE_DIR"
rsi-arena launch --experiment-toml runs/experiment.toml \
  --workspace-root "$JUDGE_DIR/candidate" --run-root runs/revised
```

Use `--evaluation ID` to review a single publication. With `--all-development`
the Judge requires exactly one measured forecast per development task. You can
pass multiple `--run` roots for disjoint subsets of the same campaign. All must
match the seed tree, build, model, image and runtime.

For another round, use the rescored run as `--run`, the revised candidate as
`--seed`, the prior batch Judge directory as `--previous-round` and a new
`--output`. The Judge checks the prior tree, campaign, inputs and outcomes
before showing paired results. Compare scores on identical evidence. After
review, these are in-sample results. Assess generalization separately on unseen
markets. The commands above never run the held-out adapter.

The Judge may add `skills/<name>/SKILL.md` with YAML `name` and `description`
or define delegates in `agents/<name>.md`. Delegates share the trial's provider
route and news snapshot. Set `enable_subagents` to true to supply a generic
worker when the candidate has no agents directory. Completed child calls are
included in usage.

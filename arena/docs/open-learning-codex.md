# Open Learning with Codex

Open Learning lets a Codex Judge inspect the training set, edit a solver, choose
which tasks to run, and nominate a frozen version. It uses the existing Arena
benchmark, candidate workspace and evaluation machinery. Existing experiments
keep their A/B protocol unless the profile is enabled.

For a complete example, generate a [Polymarket experiment](polymarket-news.md#open-learning-with-pi)
with `--open-learning`, or follow the [Trading guide](trading.md). Both support
a Pi solver. The [offline Trading example](../examples/trading/learn.py) also
demonstrates how a trusted Python optimizer can drive the same training client.

## Configure the Judge

Set the profile inside the existing `[baseline.config]` of a Codex experiment.
Replace any prompt that asks Codex to submit A/B attempts. The campaign cell in
each benchmark's frozen configuration must use method `codex`. When starting
from a formal A/B example, review its explicit retry count and budget settings.

```toml
[baseline.config]
profile = "open_learning"
prompt = "Improve the solver using only the supplied training materials."
max_resumes = 1
sandbox_backend = "bwrap"
# For native Codex, provide the path to the Judge's auth file.
auth_file = "~/.codex/auth.json"

[arena]
candidate_cap = 10
rollout_cap = 100
token_cap = 1000000
wall_seconds = 3600
held_out_submission = "manual"
```

The four targets are optional. The Judge may continue past them. Individual
solver timeouts and any explicit Codex `baseline.config.budget_usd` still apply.
The launcher creates a private Codex home. For a custom provider use the
Judge's `provider`, `provider_env_key`, `provider_base_url` and `model` settings
in place of `auth_file`, with a matching `[baseline.env]` entry. Keep solver
credentials on the host and keep run directories private. The native Judge has
network access by default. Restrict egress at the host when enforcing an
offline benchmark's model-only access policy.

```sh
rsi-arena baseline launch --baseline codex --experiment-toml "$experiment" \
  --run-root "$run" --workspace-root "$workspace"
```

The generic `rsi-arena launch` entrypoint runs a configured `baseline.command`
as a trusted operator process with host access. Use that route only for trusted
drivers such as the offline examples. Each example isolates the evaluated
strategy in its own worker.

## Inside the Judge workspace

Use the staged client from the Judge shell. The prompt and `rsi-arena context
--json` list the manifest for each benchmark. Read the `tasks` array in each
`manifest.json`. Every row supplies a `task_id`, `material_path` and
`artifacts_path` relative to that manifest's directory. Reading tasks consumes
no rollouts. The evaluator keeps the held-out data separate.

```sh
rsi-arena run "$benchmark" "$task" --request-key trial-001 --json
rsi-arena feedback "$benchmark" "$run_id" --json
rsi-arena finish "$candidate_version" --json
```

A trial freezes the exact workspace snapshot evaluated by the solver. Its
receipt gives the evaluation ID in `run_id`, the Git tree in `candidate_version`,
and a workspace-relative `evidence_path`. Resolve any manifest, trace or
trajectory paths under that directory. The full result and usage live in
`result.json` and `usage.json`, including when `truncated` is true. A solver
may produce useful artifacts without a numeric score.

Reuse the same key for the same task to recover a published receipt, even
after changing the solver or resuming the run. Each key belongs to one task
within the run. Use a fresh key for a repeat. If execution stopped before
publishing a receipt, Arena reports that interruption and requires a new key
to avoid repeating a potentially billable call automatically.

Run `rsi-arena finish` to select the current workspace, `rsi-arena finish seed`
for the initial version or pass a previous `git-tree-sha1:...` version. The
first final choice is immutable. Codex has up to 60 seconds to report its last
turn and usage.

## Operator controls and evaluation

```sh
# Request a stop from another shell. An admitted solver trial can finish.
rsi-arena baseline stop --run-root "$run"

# After fixing a failed Judge process, continue the stored session.
rsi-arena baseline resume --baseline codex --run-root "$run"

# After a Judge finish, export the nomination into a new directory.
rsi-arena export-candidate --run-root "$run" --output "$winner"

# Compare the seed and nomination on the same held-out tasks.
rsi-arena held-out --run-root "$run" --json
```

An operator stop is terminal and creates no nomination. A Judge process error
is retried once by default. Exhausting consecutive retries produces
`judge_process_failed` and a nonzero exit status. The run layout under
`$run/run-tree` contains `trajectory/raw/`, `results/learning-completion.json`
and `results/run-result.json`. Budget observations include measured overages
and token coverage by role. Missing counts are marked unknown or partial.

The default held-out mode is manual. Use `held_out_submission = "auto"` to
evaluate a successful nomination after launch. Once a final roster is frozen,
only evaluation can resume. Trading and Trading-News require the dedicated
`rsi-arena-trading select` and `rsi-arena-trading test` steps in manual mode
so that private validation chooses the sole test candidate.

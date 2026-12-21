#!/usr/bin/env bash
# Prepare Pi's per-run resources in the guest. Child Pi processes inherit the same state.
set -eu
checkout=$1
relay=$2
shift 2
state=${PI_CODING_AGENT_DIR:?}
extra=()

if [[ -d "$checkout/skills" && ! -e "$state/skills" ]]; then
    ln -s "$checkout/skills" "$state/skills"
fi

if [[ -d "$checkout/agents" || ${ARENA_PI_ENABLE_SUBAGENTS:-0} == 1 ]]; then
    extension="$checkout/packages/coding-agent/examples/extensions/subagent/index.ts"
    if [[ ! -f "$extension" ]]; then
        echo "Pi subagents requested but the candidate is missing $extension" >&2
        exit 1
    fi
    if [[ -d "$checkout/agents" ]]; then
        if [[ ! -e "$state/agents" ]]; then
            ln -s "$checkout/agents" "$state/agents"
        fi
    else
        mkdir -p "$state/agents"
        cat > "$state/agents/worker.md" <<'AGENT'
---
name: worker
description: Investigate a delegated question using the available evidence.
---
Investigate the assigned question and return your findings and evidence to the parent.
AGENT
    fi
    extra+=(--extension "$extension")
fi

exec node --import "$relay" "$checkout/packages/coding-agent/dist/cli.js" "${extra[@]}" "$@"

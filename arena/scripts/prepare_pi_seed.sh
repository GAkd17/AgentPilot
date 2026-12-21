#!/usr/bin/env bash
# Prepare an editable Pi seed and verify its frozen tree with the Arena runner's build.
set -euo pipefail

if (( $# < 1 || $# > 3 )); then
    echo "Usage: $0 OUTPUT [UPSTREAM_CHECKOUT_OR_URL [PI_AI_1.4.0_TGZ]]" >&2
    exit 2
fi

output=$(realpath -m -- "$1")
upstream=${2:-https://github.com/earendil-works/pi.git}
release=${3:-}
revision=4a080252f06caf63a525d7873c5d94d3c23887e0
release_url=https://registry.npmjs.org/@earendil-works/pi-ai/-/pi-ai-1.4.0.tgz
release_hash=b40e2ba8bb6fc332908f8b96e837dc2d1fdfb45eb9cd382f5aed111462981e3c
lock_hash=34fc1e9c534291db36d63ffb9dad6c962fdc5bc49afd6d802d381ae5844003a3
seed_tree=fe7f8e4c59da8c95942cc681b9666bc85c2f1498
if [[ -e "$output" || -L "$output" ]]; then
    echo "Choose a new output directory: $output" >&2
    exit 2
fi
if [[ -d "$upstream" ]]; then upstream=$(realpath -- "$upstream"); fi
if [[ -n "$release" ]]; then release=$(realpath -- "$release"); fi

mkdir -p -- "$(dirname -- "$output")"
stage=$(mktemp -d -- "${output}.XXXXXX")
trap 'rm -rf -- "$stage"' EXIT
if [[ -z "$release" ]]; then
    release=$stage/pi-ai-1.4.0.tgz
    curl -fsSL --retry 2 "$release_url" --output "$release"
fi
printf '%s  %s\n' "$release_hash" "$release" | sha256sum --check --status -

seed=$stage/seed
git init -q "$seed"
git -C "$seed" fetch -q --update-shallow --no-tags --depth=1 "$upstream" "$revision"
git -C "$seed" checkout -q --detach "$revision"
tar -xzf "$release" -C "$seed/packages/ai/src/providers" --strip-components=3 package/dist/providers/data
(
    cd "$seed"
    printf '%s  package-lock.json\n' "$lock_hash" | sha256sum --check --status -
    npm run check:model-data
    git add -f -- packages/ai/src/providers/data
    if [[ $(git write-tree) != "$seed_tree" ]]; then
        echo "Unexpected seed tree for the pinned Pi source and catalog" >&2
        exit 1
    fi
    # Keep the checkpoint commit reproducible as well as its content tree.
    GIT_AUTHOR_DATE=$(git show -s --format=%aI HEAD)
    export GIT_AUTHOR_DATE GIT_COMMITTER_DATE="$GIT_AUTHOR_DATE"
    git -c user.name=Arena -c user.email=arena@localhost -c commit.gpgSign=false \
        commit -qm 'Freeze Pi 1.4.0 release model data'
)

mkdir "$stage/build"
git -C "$seed" archive "$seed_tree" | tar -x -C "$stage/build"
(
    cd "$stage/build"
    npm ci --cache "$stage/npm-cache" --ignore-scripts --prefer-offline --no-audit --no-fund
    npm run build:offline
    version=$(node packages/coding-agent/dist/cli.js --version)
    if [[ "$version" != 1.4.0 ]]; then
        echo "Unexpected Pi CLI version: $version" >&2
        exit 1
    fi
    export LC_ALL=C
    build_hash=$(find packages -path '*/dist/*' -type f -print0 | sort -z | xargs -0 sha256sum | sha256sum | cut -d' ' -f1)
    {
        printf 'upstream_commit=%s\nseed_tree=%s\npi_version=%s\n' "$revision" "$seed_tree" "$version"
        printf 'catalog_release_sha256=%s\nlockfile_sha256=%s\nbuild_sha256=%s\n' "$release_hash" "$lock_hash" "$build_hash"
        printf 'node_version=%s\nnpm_version=%s\n' "$(node --version)" "$(npm --version)"
    } > "$stage/seed-receipt.txt"
)
mv -T -- "$stage" "$output"
trap - EXIT
cat "$output/seed-receipt.txt"

#!/bin/sh
# Run from the candidate root with an offline Python environment and a fresh output path.
set -eu
umask 077
out=${1:?usage: sh eval/competition_rc/replay-historical.sh NEW_OUTPUT_DIRECTORY}
python=${PYTHON:-python3}
historical=8cb9944e76a4145926e639a8beeb1c38c708640a
repo=$(git rev-parse --show-toplevel)
mkdir "$out"
out=$(cd "$out" && pwd)
mkdir "$out/runners"
git -C "$repo" archive "$historical" eval/competition_innovation/run_benchmark.py \
    eval/competition_innovation/record_benchmark.py > "$out/snapshot.tar"
tar -xf "$out/snapshot.tar" -C "$out/runners"
runners="$out/runners/eval/competition_innovation"

export PYTHONPATH="$repo/backend${PYTHONPATH:+:$PYTHONPATH}"
export PYTHONDONTWRITEBYTECODE=1 HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 ANONYMIZED_TELEMETRY=False
run() (
    name=$1
    directory=$2
    shift 2
    status=0
    "$python" "$runners/$name.py" --repo-root "$repo" --output-dir "$out/$directory" --strict "$@" \
        > "$out/$name.stdout.txt" 2> "$out/$name.stderr.txt" || status=$?
    printf '%s %s\n' "$name" "$status" >> "$out/exit-status.txt"
    return "$status"
)

status=0
run run_benchmark components || status=$?
run record_benchmark guide-loop --seed 20260501 || status=$?
exit "$status"

#!/usr/bin/env bash
# Sync lightweight experiment summaries (configs + analysis outputs) from a
# local or remote results directory into a local folder for offline analysis
# and plotting. Excludes heavy raw logs, output-*.csv, perf-stat.csv, and
# turbostat.txt by default.
#
# Examples:
#   # Local desktop results -> summaries/<hostname>/
#   ./sync-summaries.sh --log /home/prateeks/code/experiment-log.jsonl
#
#   # Remote v-021 -> summaries/v-021/
#   ./sync-summaries.sh --host v-021 v-021:/data2/results
#
#   # Remote CloudLab node -> summaries/cloudlab/ (also copy experiment-log.jsonl)
#   ./sync-summaries.sh --host cloudlab \
#     --log user@node.cloudlab.us:/opt/iluvatar/pp-expts/experiment-log.jsonl \
#     user@node.cloudlab.us:/mydata/results
#
#   # Dry run first
#   ./sync-summaries.sh -n v-021:/data2/results

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
HOST_LABEL=""
LOG_SRC=""
DRY_RUN=0
DELETE_FLAG=0
INCLUDE_LOGS=0
INCLUDE_OUTPUT=0
SOURCE=""
DEST=""

usage() {
  cat <<EOF
Usage: $(basename "$0") [options] [SOURCE] [DEST]

Arguments:
  SOURCE            Local path or [user@]host:/path (default: ${ROOT}/results)
  DEST              Local destination directory (default: ${ROOT}/summaries/<host>)

Options:
  --host NAME       Host label used for default DEST subdir (default: remote host or hostname -s)
  --log FILE        Also copy an experiment-log.jsonl (local or [user@]host:/path) into DEST/
  --include-logs    Also include analysis/*.log (large!)
  --include-output  Also include output-*.csv (needed for tracecmp.py paired drilldowns)
  --delete          Delete files in DEST that no longer exist in SOURCE
  -n, --dry-run     Preview what rsync would transfer without writing files
  -h, --help        Show this help
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --host) HOST_LABEL="$2"; shift 2 ;;
    --log) LOG_SRC="$2"; shift 2 ;;
    --include-logs) INCLUDE_LOGS=1; shift ;;
    --include-output) INCLUDE_OUTPUT=1; shift ;;
    --delete) DELETE_FLAG=1; shift ;;
    -n|--dry-run) DRY_RUN=1; shift ;;
    -h|--help) usage; exit 0 ;;
    -*)
      echo "Unknown option: $1" >&2
      usage >&2
      exit 1
      ;;
    *)
      if [[ -z "$SOURCE" ]]; then
        SOURCE="$1"
      elif [[ -z "$DEST" ]]; then
        DEST="$1"
      else
        echo "Unexpected argument: $1" >&2
        usage >&2
        exit 1
      fi
      shift
      ;;
  esac
done

SOURCE="${SOURCE:-${ROOT}/results}"
IS_REMOTE=0
if [[ "$SOURCE" == *:* ]]; then
  IS_REMOTE=1
fi

if [[ -z "$HOST_LABEL" ]]; then
  if [[ "$IS_REMOTE" -eq 1 ]]; then
    remote_part="${SOURCE%%:*}"
    HOST_LABEL="${remote_part#*@}"
  else
    HOST_LABEL="$(hostname -s)"
  fi
fi

DEST="${DEST:-${ROOT}/summaries/${HOST_LABEL}}"

# Ensure trailing slash so rsync traverses into SOURCE (including if it's a symlink)
SRC_NORM="${SOURCE%/}/"
DEST_NORM="${DEST%/}/"

if [[ "$IS_REMOTE" -eq 0 && ! -d "${SOURCE%/}" ]]; then
  echo "error: local source directory does not exist: ${SOURCE}" >&2
  exit 1
fi

RSYNC_ARGS=(
  -a
  --human-readable
  --info=stats2
  --prune-empty-dirs
  --include='*/'
  --include='experiment-config.json'
  --include='config-sources.json'
  --include='resolved-metadata.csv'
  --include='run-meta.json'
  --include='analysis/analysis.md'
  --include='analysis/summary.json'
  --include='analysis/analysis.json'
  --include='analysis/function_summary.csv'
  --include='analysis/status_summary.csv'
  --include='analysis/failed_invocations.csv'
  --include='analysis/load_gen_timing.txt'
)

if [[ "$INCLUDE_LOGS" -eq 1 ]]; then
  RSYNC_ARGS+=(--include='analysis/*.log')
fi
if [[ "$INCLUDE_OUTPUT" -eq 1 ]]; then
  RSYNC_ARGS+=(--include='output-*.csv')
fi

RSYNC_ARGS+=(--exclude='*')

if [[ "$IS_REMOTE" -eq 1 ]]; then
  RSYNC_ARGS+=(-z)
fi
if [[ "$DELETE_FLAG" -eq 1 ]]; then
  RSYNC_ARGS+=(--delete)
fi
if [[ "$DRY_RUN" -eq 1 ]]; then
  RSYNC_ARGS+=(--dry-run --itemize-changes)
else
  mkdir -p "${DEST_NORM}"
fi

echo "Syncing summaries: ${SRC_NORM} -> ${DEST_NORM}"
rsync "${RSYNC_ARGS[@]}" "${SRC_NORM}" "${DEST_NORM}"

# Optional experiment-log.jsonl
if [[ -z "$LOG_SRC" && "$IS_REMOTE" -eq 0 && -f "${ROOT}/experiment-log.jsonl" ]]; then
  LOG_SRC="${ROOT}/experiment-log.jsonl"
fi

if [[ -n "$LOG_SRC" ]]; then
  echo "Syncing log: ${LOG_SRC} -> ${DEST_NORM}experiment-log.jsonl"
  LOG_ARGS=(-a --human-readable)
  [[ "$LOG_SRC" == *:* ]] && LOG_ARGS+=(-z)
  [[ "$DRY_RUN" -eq 1 ]] && LOG_ARGS+=(--dry-run --itemize-changes)
  rsync "${LOG_ARGS[@]}" "${LOG_SRC}" "${DEST_NORM}experiment-log.jsonl"
fi

if [[ "$DRY_RUN" -eq 0 ]]; then
  echo "Done. Local size: $(du -sh "${DEST_NORM}" | awk '{print $1}')"
fi

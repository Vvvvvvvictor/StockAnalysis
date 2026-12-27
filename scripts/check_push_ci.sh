#!/usr/bin/env bash
# Pages consumes the independent Ubuntu result and never runs the suite.
set -euo pipefail
for attempt in {1..9}; do
  if ! runs=$(timeout 15s gh api --method GET "repos/$GITHUB_REPOSITORY/actions/workflows/ci.yml/runs" \
      -f event=push -f head_sha="$GITHUB_SHA" -f branch="$GITHUB_REF_NAME" -F per_page=1); then
    break
  fi
  result=$(jq -r '.workflow_runs[0] |
    select(.head_sha == env.GITHUB_SHA and .head_branch == env.GITHUB_REF_NAME
      and .event == "push" and .head_repository.full_name == env.GITHUB_REPOSITORY) |
    if .status == "completed" then .conclusion else .status end' <<< "$runs")
  case "$result" in
    success)
      jq -r '"Verified Ubuntu push CI: " + .workflow_runs[0].html_url' <<< "$runs" >> "$GITHUB_STEP_SUMMARY"
      exit 0 ;;
    queued|in_progress|waiting|pending)
      if (( attempt < 9 )); then sleep 15; fi ;;
    *) break ;;
  esac
done
echo "::error::No successful Ubuntu push CI confirmed for $GITHUB_REF_NAME at $GITHUB_SHA. Check CI before retrying Pages."
exit 1

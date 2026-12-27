#!/usr/bin/env bash
set -eu
cd "$(dirname "$0")/.."
: "${VRT_DATA_RIGHTS:?Confirm redistribution rights before publishing}"
test "$VRT_DATA_RIGHTS" = confirmed
uv run vrt pipeline
uv run python scripts/gate.py site
uv run python scripts/check_site.py site
work=$(mktemp -d)
git init -q -b vrt-site "$work"
git -C "$work" remote add origin "$(git remote get-url origin)"
if git ls-remote --exit-code origin refs/heads/vrt-site >/dev/null; then
  git -C "$work" fetch --depth 1 origin vrt-site
  git -C "$work" reset --soft FETCH_HEAD
fi
cp -R site/. "$work/"
git -C "$work" add -A
git -C "$work" commit -m 'Publish validated VRT pages'
git -C "$work" push origin HEAD:vrt-site
gh workflow run update_daily.yml -f local=true

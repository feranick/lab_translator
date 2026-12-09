#!/bin/sh
# labt-client on macOS and Linux, in one line (phnt's install-phnt-client.sh, for every instrument):
#
#   curl -fsSL https://github.com/feranick/lab_translator/releases/latest/download/install-labt-client.sh | sh -s -- --name dsxt
#
# It downloads the client built for this computer (one executable: no Node.js or Python needed), checks it against
# its SHA-256 from the same release, puts it in ~/.labt-client/bin and runs `labt-client install --name NAME` for each
# --name given (an entry per instrument: ls6t, phnt, dsxt...), or `labt-client install` (one entry, labt, for any
# instrument, one at a time) without one. Each adds the entry to the chat apps it finds (ChatGPT desktop / Codex,
# Gemini CLI, Cursor, Claude Code, Copilot, Windsurf, LM Studio, LM Studio Bionic) and says what it did. Other options
# go to install as they are (e.g. --apps codex,gemini). Run again to update or to add an instrument.
# Claude desktop: labt-client-<instrument>.mcpb instead. Remove: ~/.labt-client/bin/labt-client uninstall --name NAME
#
# A file fetched with curl carries no quarantine flag, so macOS Gatekeeper does not block it (the client is not
# signed with an Apple Developer ID).
set -eu

REPO="https://github.com/feranick/lab_translator"
BASE="${LABT_CLIENT_BASE:-$REPO/releases/latest/download}"

say() { printf '%s\n' "labt-client: $*"; }

names=""
rest=""
while [ $# -gt 0 ]; do
  case "$1" in
    --name) [ $# -ge 2 ] || { say "--name needs a value (ls6t, phnt, dsxt...)"; exit 2; }
            names="$names $2"; shift 2 ;;
    --name=*) names="$names ${1#--name=}"; shift ;;
    *) rest="$rest $1"; shift ;;
  esac
done

os=$(uname -s)
arch=$(uname -m)
case "$os-$arch" in
  Darwin-arm64) target=macos-arm64 ;;
  Darwin-x86_64) target=macos-x64 ;;
  Linux-x86_64) target=linux-x64 ;;
  *) say "no build for $os $arch: use the Python client (python3 labt_client.py; USER_GUIDE.md, 'By hand')"; exit 1 ;;
esac

home_dir="${HOME:?}"
bin="$home_dir/.labt-client/bin"
mkdir -p "$bin"
chmod 700 "$home_dir/.labt-client" 2>/dev/null || true

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT INT TERM

say "downloading the client for $target ..."
curl -fsSL "$BASE/labt-client-$target.gz" -o "$tmp/labt-client.gz"
curl -fsSL "$BASE/labt-client-$target.sha256" -o "$tmp/sum"
gunzip "$tmp/labt-client.gz"

want=$(cut -d ' ' -f 1 < "$tmp/sum")
if command -v shasum >/dev/null 2>&1; then
  got=$(shasum -a 256 "$tmp/labt-client" | cut -d ' ' -f 1)
else
  got=$(sha256sum "$tmp/labt-client" | cut -d ' ' -f 1)
fi
if [ "$want" != "$got" ]; then
  say "the download does not match its checksum: NOT installed (try again; if it repeats, tell the instrument's admin)"
  exit 1
fi

chmod 755 "$tmp/labt-client"
mv -f "$tmp/labt-client" "$bin/labt-client"
if [ "$os" = Darwin ]; then
  xattr -d com.apple.quarantine "$bin/labt-client" 2>/dev/null || true
fi

status=0
if [ -z "$names" ]; then
  # shellcheck disable=SC2086
  "$bin/labt-client" install $rest || status=$?
else
  for n in $names; do
    # shellcheck disable=SC2086
    "$bin/labt-client" install --name "$n" $rest || status=$?
  done
fi
exit $status

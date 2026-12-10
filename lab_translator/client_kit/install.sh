#!/bin/sh
# labt-client on macOS and Linux, in one line: __PRODUCT__ (__FOR__).
#
#   curl -fsSL __BASE__/__SCRIPT__ | sh
#
# It downloads the program built for this computer (one executable: no Node.js or Python needed), checks it against
# its SHA-256 from the same release, puts it in ~/.labt-client/bin/__PRODUCT__ and adds its entry (__ENTRY__) to the
# chat apps it finds (ChatGPT desktop / Codex, Gemini CLI, Cursor, Claude Code, Copilot, Windsurf, LM Studio, LM
# Studio Bionic), saying what it did. --name NAME (repeatable) adds an entry of that name instead (a second instrument
# of the same kind: dsxt-2; with labt's program, any instrument's name). Other options go to install as they are
# (e.g. --apps codex,gemini). Run again to update. Claude desktop: __PRODUCT__.mcpb instead.
# Remove: ~/.labt-client/bin/__PRODUCT__ uninstall
#
# Made by lab_translator.build_client (labt __LABT__) from labt's template. A file fetched with curl carries no
# quarantine flag, so macOS Gatekeeper does not block it (the program is not signed with an Apple Developer ID).
set -eu

BASE="${LABT_CLIENT_BASE:-__BASE__}"
PROG="__PRODUCT__"

say() { printf '%s\n' "$PROG: $*"; }

names=""
rest=""
while [ $# -gt 0 ]; do
  case "$1" in
    --name) [ $# -ge 2 ] || { say "--name needs a value"; exit 2; }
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
  *) say "no build for $os $arch: use labt's Python client (python3 labt_client.py; labt's USER_GUIDE.md, 'By hand')"; exit 1 ;;
esac

home_dir="${HOME:?}"
bin="$home_dir/.labt-client/bin"
mkdir -p "$bin"
chmod 700 "$home_dir/.labt-client" 2>/dev/null || true

tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT INT TERM

say "downloading the program for $target ..."
curl -fsSL "$BASE/$PROG-$target.gz" -o "$tmp/prog.gz"
curl -fsSL "$BASE/$PROG-$target.sha256" -o "$tmp/sum"
gunzip "$tmp/prog.gz"

want=$(cut -d ' ' -f 1 < "$tmp/sum")
if command -v shasum >/dev/null 2>&1; then
  got=$(shasum -a 256 "$tmp/prog" | cut -d ' ' -f 1)
else
  got=$(sha256sum "$tmp/prog" | cut -d ' ' -f 1)
fi
if [ "$want" != "$got" ]; then
  say "the download does not match its checksum: NOT installed (try again; if it repeats, tell the instrument's admin)"
  exit 1
fi

chmod 755 "$tmp/prog"
mv -f "$tmp/prog" "$bin/$PROG"
if [ "$os" = Darwin ]; then
  xattr -d com.apple.quarantine "$bin/$PROG" 2>/dev/null || true
fi

status=0
if [ -z "$names" ]; then
  # shellcheck disable=SC2086
  "$bin/$PROG" install $rest || status=$?
else
  for n in $names; do
    # shellcheck disable=SC2086
    "$bin/$PROG" install --name "$n" $rest || status=$?
  done
fi
exit $status

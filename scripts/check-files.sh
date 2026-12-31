#!/usr/bin/env nix-shell
#!nix-shell -i bash --pure
#!nix-shell -I nixpkgs=https://github.com/NixOS/nixpkgs/archive/7dcdd87373d72e7a2173e4db02e20d3d7f495cfd.tar.gz
#!nix-shell -p actionlint git jq pyright python3 ruff rumdl shellcheck shfmt taplo yamlfmt yamllint
# shellcheck shell=bash
#
# Check the layout, the lint findings and the types of each tracked file, and the
# generated reference. The header pins each tool.
#
# Usage: scripts/check-files.sh [--fix]
#
# --fix formats the files and applies the safe lint fixes.
set -euo pipefail
cd "$(dirname "$0")/.."
export RUST_LOG=warn # Taplo otherwise logs each file.

# List the files of one language in the array FILES. No file is an error, because
# a tool without input reports success.
files() {
  mapfile -t FILES < <(git ls-files -co --exclude-standard -- "$@")

  if ((${#FILES[@]} == 0)); then
    echo "check-files.sh: no $* file" >&2
    exit 1
  fi
}

files pcw '*.py' ':!scripts/blank-lines.py' && python=("${FILES[@]}")
files '*.md' && markdown=("${FILES[@]}")
files '*.sh' && shell=("${FILES[@]}")
files '*.yml' '*.yaml' .yamlfmt && yaml=("${FILES[@]}")
files '*.toml' && toml=("${FILES[@]}")
files '*.json' && json=("${FILES[@]}")
blank_lines=(python3 scripts/blank-lines.py)

if [[ ${1:-} == --fix ]]; then
  "${blank_lines[@]}" --fix "${python[@]}"
  ruff check --fix --exit-zero "${python[@]}"
  ruff format "${python[@]}"
  rumdl fmt "${markdown[@]}"
  shfmt --write "${shell[@]}"
  yamlfmt "${yaml[@]}"
  taplo fmt "${toml[@]}"

  for file in "${json[@]}"; do
    formatted=$(jq . "$file")
    printf '%s\n' "$formatted" >"$file"
  done

  python3 scripts/generate-reference.py
  exit
elif (($#)); then
  echo "usage: scripts/check-files.sh [--fix]" >&2
  exit 2
fi

failed=0

# Run each check, so that one run lists all findings.
run() {
  printf '== %s\n' "${*:1:2}"
  "$@" || failed=1
}

run ruff format --no-cache --check "${python[@]}"
run ruff check --no-cache "${python[@]}"
run "${blank_lines[@]}" "${python[@]}"
# pyrightconfig.json names the files. One run reads the code of one system.
run pyright --pythonplatform Linux
run pyright --pythonplatform Windows
run python3 scripts/generate-reference.py --check
run rumdl fmt --no-cache --check "${markdown[@]}"
# This also checks each relative link and its anchor (MD057 and MD051).
run rumdl check --no-cache "${markdown[@]}"
run shfmt --diff "${shell[@]}"
run shellcheck "${shell[@]}"
run yamlfmt -lint "${yaml[@]}"
run yamllint --strict "${yaml[@]}"
run actionlint
run taplo fmt --check "${toml[@]}"
run taplo lint "${toml[@]}"

for file in "${json[@]}"; do
  echo "== jq $file"
  diff "$file" <(jq . "$file") || failed=1
done

exit "$failed"

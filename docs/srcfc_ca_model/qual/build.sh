#!/usr/bin/env bash
# Usage: NODE_PATH=<dir containing pptxgenjs> bash build.sh [1 2 3 4]
# Builds the 责任贡献 deck (when no args) and the four 专业能力举证 decks, then converts them to PDF.
set -euo pipefail
cd "$(dirname "$0")"
LO=(soffice -env:UserInstallation=file:///tmp/lo_profile_qual --headless --convert-to pdf --outdir .)
if [ $# -eq 0 ]; then
  node build_qual_deck.js
  "${LO[@]}" 源端流控_算法研究_责任贡献.pptx
fi
node build_ability.js "$@"
for f in 专业能力举证_*.pptx; do
  k="${f#专业能力举证_}"; k="${k%%_*}"
  if [ $# -eq 0 ] || [[ " $* " == *" $k "* ]]; then "${LO[@]}" "$f"; fi
done

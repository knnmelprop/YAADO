#!/usr/bin/env bash
#
# YAADO has no active submodules now. This script points out checkouts that older clones
# still hold, and keeps the SUAVE setup, commented out, for when SUAVE comes back
# (see the note at the top of .gitmodules).

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# Former submodules: pulling their removal leaves the checkouts behind.
for name in su2 openvsp pycycle suave; do
  if [ -e "external/$name" ] && ! git config -f .gitmodules --get "submodule.external/$name.path" >/dev/null; then
    echo "NOTE: external/$name is left over from a removed submodule and is no longer used." >&2
    echo "      Remove it with: rm -rf external/$name .git/modules/external/$name" >&2
  fi
done

# ---- SUAVE (commented out; uncomment together with its .gitmodules block) ----
# git submodule update --init --recursive
#
# EXPECTED_SUAVE="6554d2b3d1e7c2f1d4ba572aec99e1fd69d34a93"   # tag 2.5.2
# actual_suave="$(git -C external/suave rev-parse HEAD)"
# if [ "$actual_suave" != "$EXPECTED_SUAVE" ]; then
#   echo "WARNING: external/suave is at $actual_suave, expected $EXPECTED_SUAVE (tag 2.5.2)." >&2
#   exit 1
# fi
#
# echo "Installing SUAVE legacy dependencies to bypass outdated setup.py..."
# uv pip install "setuptools<70" wheel scikit-learn plotly numpy scipy
# echo "Installing SUAVE..."
# uv pip install --no-build-isolation -e ./external/suave/trunk

echo "No submodules to set up."

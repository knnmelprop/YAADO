#!/usr/bin/env bash
#
# Initializes and pins external/ submodules (SUAVE, pyCycle, OpenVSP). It then automatically installs SUAVE into the active
# virtual environment using `--no-build-isolation` to bypass
# legacy setup.py failures.
#
# external/openvsp (412 MB) checked out adds real weight to a full recursive clone.
# SU2 is not a submodule: YAADO runs an installed SU2_CFD (see the SU2 module README).

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

# external/su2 was a submodule until #160. Pulling that change leaves its checkout behind.
if [ -e external/su2 ] && ! git config -f .gitmodules --get submodule.external/su2.path >/dev/null; then
  echo "NOTE: external/su2 is left over from the old SU2 submodule (about 257 MB) and is no" >&2
  echo "      longer used. Remove it with: rm -rf external/su2 .git/modules/external/su2" >&2
fi

echo "YAADO: initializing submodules..."
git submodule update --init --recursive

EXPECTED_SUAVE="6554d2b3d1e7c2f1d4ba572aec99e1fd69d34a93"
EXPECTED_PYCYCLE="5a6fe40059211312f4b6d86d1a2bb1d913073ce8"
EXPECTED_OPENVSP="458d26ad88cf0167dcb3d7c70846e771cbf0e841"

actual_suave="$(git -C external/suave rev-parse HEAD)"
actual_pycycle="$(git -C external/pycycle rev-parse HEAD)"
actual_openvsp="$(git -C external/openvsp rev-parse HEAD)"

status=0
check() {
  local name="$1" actual="$2" expected="$3" ref_label="$4"
  if [ "$actual" != "$expected" ]; then
    echo "WARNING: external/$name is at $actual, expected $expected ($ref_label)." >&2
    status=1
  fi
}
check suave "$actual_suave" "$EXPECTED_SUAVE" "tag 2.5.2"
check pycycle "$actual_pycycle" "$EXPECTED_PYCYCLE" "tag 4.1.2"
check openvsp "$actual_openvsp" "$EXPECTED_OPENVSP" "tag OpenVSP_3.51.0"

if [ "$status" -eq 0 ]; then
  echo "Submodules OK: external/suave @ 2.5.2, external/pycycle @ 4.1.2, external/openvsp @ 3.51.0"
  
  echo ""
  echo "Installing SUAVE legacy dependencies to bypass outdated setup.py..."
  uv pip install "setuptools<70" wheel scikit-learn plotly numpy scipy

  echo "Installing SUAVE..."
  uv pip install --no-build-isolation -e ./external/suave/trunk
  
  echo "SUAVE bootstrap complete!"
else
  echo "One or more submodules are NOT at their pinned ref" >&2
fi

exit "$status"

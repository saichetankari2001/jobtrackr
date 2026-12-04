#!/usr/bin/env bash
# Builds api/build/lambda.zip for the arm64 Python 3.13 Lambda runtime.
# Works on any machine (macOS or CI): pip downloads Linux arm64 wheels instead of building locally.
set -euo pipefail

API_DIR="$(cd "$(dirname "$0")" && pwd)"
BUILD="$API_DIR/build"
PYTHON="${PYTHON:-python3}"

rm -rf "$BUILD"
mkdir -p "$BUILD/package"

"$PYTHON" -m pip install --quiet --disable-pip-version-check \
  -r "$API_DIR/requirements.txt" \
  --platform manylinux2014_aarch64 --only-binary=:all: \
  --python-version 3.13 --implementation cp \
  --target "$BUILD/package"

cp -R "$API_DIR/app" "$BUILD/package/app"
find "$BUILD/package" -name "__pycache__" -type d -prune -exec rm -rf {} +

(cd "$BUILD/package" && zip -qr9 "$BUILD/lambda.zip" .)
echo "Built $BUILD/lambda.zip ($(du -h "$BUILD/lambda.zip" | cut -f1))"

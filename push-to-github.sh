#!/usr/bin/env bash
# 用法：./push-to-github.sh <github-repo-url>
# 例：  ./push-to-github.sh git@github.com:jiahaozhu/ttm-tester.git
#       ./push-to-github.sh https://github.com/jiahaozhu/ttm-tester.git
set -e
if [ -z "$1" ]; then
  echo "usage: $0 <github-repo-url>" >&2
  exit 1
fi
URL="$1"
cd "$(dirname "$0")"
if git remote | grep -q "^origin$"; then
  git remote set-url origin "$URL"
else
  git remote add origin "$URL"
fi
git push -u origin main
echo "✓ pushed to $URL"

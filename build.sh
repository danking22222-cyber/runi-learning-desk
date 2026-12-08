#!/bin/bash
# joins src/css and src/js into site/dist/ (two files instead of thirty)
set -e
cd "$(dirname "$0")"
mkdir -p site/dist
: > site/dist/app.css
: > site/dist/app.js
while read -r f || [ -n "$f" ]; do
  case "$f" in
    *.css) cat "src/$f" >> site/dist/app.css; echo >> site/dist/app.css ;;
    *.js) cat "src/$f" >> site/dist/app.js; echo ";" >> site/dist/app.js ;;
  esac
done < <(tr -d '\r' < src/build-list.txt)

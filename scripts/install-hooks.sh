#!/bin/sh
set -eu

if ! repo_root=$(git rev-parse --show-toplevel 2>/dev/null); then
  echo "install-hooks: exécuter ce script dans un clone Git." >&2
  exit 1
fi

cd "$repo_root"

hook=".githooks/pre-push"

if [ ! -f "$hook" ]; then
  echo "install-hooks: fichier introuvable: $hook" >&2
  exit 1
fi

git config --local core.hooksPath .githooks
chmod +x "$hook"

configured_path=$(git config --local --get core.hooksPath || true)
if [ "$configured_path" != ".githooks" ]; then
  echo "install-hooks: core.hooksPath vaut '${configured_path}', attendu '.githooks'." >&2
  exit 1
fi

if [ ! -x "$hook" ]; then
  echo "install-hooks: $hook n'est pas exécutable après chmod." >&2
  exit 1
fi

tracked_mode=$(git ls-files -s -- "$hook" | awk '{print $1}')
if [ -z "$tracked_mode" ]; then
  echo "install-hooks: $hook n'est pas suivi par Git; committez-le avec le mode 100755." >&2
  exit 1
fi

if [ "$tracked_mode" != "100755" ]; then
  echo "install-hooks: mode Git de $hook = $tracked_mode; attendu 100755." >&2
  exit 1
fi

echo "install-hooks: core.hooksPath=.githooks"
echo "install-hooks: $hook exécutable (mode Git 100755)"

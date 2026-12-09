#!/usr/bin/env bash
# Wardo in one line, on a fresh Linux server (Ubuntu, Debian...):
#   curl -fsSL https://raw.githubusercontent.com/getwardo/wardo/main/install.sh | bash
# Installs Docker if it is missing (with your approval), downloads Wardo into ~/wardo, then asks its questions.
set -euo pipefail

DIR=${WARDO_DIR:-$HOME/wardo}
REPO=https://github.com/getwardo/wardo.git

say() { printf '%s\n' "$*"; }
die() { printf '✗ %s\n' "$*" >&2; exit 1; }
confirm() {  # the script itself comes through a pipe: questions are read from the terminal
  local answer
  read -r -p "$1 (Y/n) " answer </dev/tty || answer=n
  [[ -z "$answer" || "$answer" =~ ^[YyOo] ]]
}

[ "$(uname -s)" = Linux ] || die "Wardo runs on a Linux server."
sudo=""
[ "$(id -u)" -eq 0 ] || sudo="sudo"

if ! command -v docker >/dev/null 2>&1; then
  say "Docker is not installed. Wardo runs in Docker containers."
  confirm "Install Docker now (official script from get.docker.com)?" || die "Install Docker, then run this again."
  curl -fsSL https://get.docker.com | $sudo sh
  if [ -n "$sudo" ]; then
    $sudo usermod -aG docker "$USER"
    say "Docker is installed. Log out and back in (so that your account can use Docker), then run this again."
    exit 0
  fi
fi
docker compose version >/dev/null 2>&1 || die "the Docker Compose plugin is missing: https://docs.docker.com/compose/install/linux/"
command -v git >/dev/null 2>&1 || { say "Installing git..."; $sudo apt-get update -qq && $sudo apt-get install -y -qq git; }

if [ -d "$DIR/.git" ]; then
  say "Wardo is already in $DIR."
else
  say "Downloading Wardo into $DIR..."
  git clone -q "$REPO" "$DIR"
  latest=$(git -C "$DIR" tag -l 'v*' --sort=-v:refname | head -1)
  [ -z "$latest" ] || git -C "$DIR" -c advice.detachedHead=false checkout -q "$latest"
fi
cd "$DIR"
exec ./wardo setup </dev/tty

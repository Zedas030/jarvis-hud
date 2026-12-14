#!/usr/bin/env bash
# Changes made on the Jarvis server itself (Claude there via Remote Control or the web terminal, e.g. at
# night from the phone) -> this checkout, where Jarvis is developed.
#
#   bash scripts/server-night.sh            show what is waiting on the server
#   bash scripts/server-night.sh fetch      apply the server's new commits to this working tree (uncommitted),
#                                           then sync Claude's Jarvis memory both ways
#   bash scripts/server-night.sh memory     only sync Claude's Jarvis memory (PC <-> server, newer file wins)
#
# Since 2026-12-07 the server's code folder is a git repo of its own: branch "server", tag "deployed" = the
# state of the last deploy-server.sh from here, tag "fetched" = last commit taken over with "fetch".
# deploy-server.sh refuses to deploy while the server holds commits that were not fetched, or uncommitted
# changes — a deploy would overwrite them.
#
# Claude's project memory folders (Claude Code names them after the project path); adjust to your paths:
#   JARVIS_CLAUDE_MEMORY_PC      default ~/.claude/projects/C--Users-user-jarvis-hud/memory
#   JARVIS_CLAUDE_MEMORY_SERVER  default .claude/projects/-home-user-jarvis-hud/memory (relative to the server home)
set -euo pipefail
cd "$(dirname "$0")/.."

envval() { { grep -E "^$1=" .env 2>/dev/null || true; } | tail -1 | cut -d= -f2- | tr -d '\r"' | cut -d, -f1; }
server="$(envval JARVIS_SERVER_SSH)"
dir="$(envval JARVIS_SERVER_DIR)"; dir="${dir:-jarvis-hud}"
[ -n "$server" ] || { echo "No server: set JARVIS_SERVER_SSH in .env."; exit 1; }
mode="${1:-status}"
on_server() { ssh -o BatchMode=yes "$server" "$@"; }

pc_mem="${JARVIS_CLAUDE_MEMORY_PC:-$HOME/.claude/projects/C--Users-user-jarvis-hud/memory}"
srv_mem="${JARVIS_CLAUDE_MEMORY_SERVER:-.claude/projects/-home-user-jarvis-hud/memory}"

memory() {
    mkdir -p "$pc_mem"
    on_server "mkdir -p $srv_mem && cd $srv_mem && tar -cf - --files-from=/dev/null \$(ls *.md 2>/dev/null)" \
        | tar -xf - --keep-newer-files --warning=no-ignore-newer -C "$pc_mem"
    (cd "$pc_mem" && tar -cf - --files-from=/dev/null $(ls *.md 2>/dev/null)) \
        | on_server "tar -xf - --keep-newer-files --warning=no-ignore-newer -C $srv_mem"
    echo "Claude's Jarvis memory synced (PC <-> server, the newer file wins)."
}

waiting() {
    on_server "cd '$dir' && [ -d .git ] || exit 0
        excl=''; git rev-parse -q --verify fetched >/dev/null && excl='^fetched'
        git log --format='  %h %ad %s' --date=format:'%Y-%m-%d %H:%M' HEAD ^deployed \$excl
        git status --short | sed 's/^/  open: /'"
}

case "$mode" in
    status)
        w="$(waiting)"
        if [ -n "$w" ]; then echo "Waiting on the server:"; echo "$w"; echo "Take over: bash scripts/server-night.sh fetch"
        else echo "Nothing waiting on the server."; fi
        ;;
    fetch)
        dirty="$(on_server "cd '$dir' && git status --short")"
        if [ -n "$dirty" ]; then
            echo "The server holds uncommitted changes:"; echo "$dirty"
            echo "Commit them there first (Claude on the server: \"commit your changes\") or discard them."
            exit 1
        fi
        git fetch -q --no-tags "$server:$dir" 2>/dev/null \
            +refs/heads/server:refs/jarvis-server/server +refs/tags/deployed:refs/jarvis-server/deployed
        base=refs/jarvis-server/deployed
        if on_server "cd '$dir' && git rev-parse -q --verify fetched >/dev/null"; then
            git fetch -q --no-tags "$server:$dir" +refs/tags/fetched:refs/jarvis-server/fetched
            # only what came after the last "fetch" (and after the last deploy)
            if git merge-base --is-ancestor refs/jarvis-server/deployed refs/jarvis-server/fetched; then
                base=refs/jarvis-server/fetched
            fi
        fi
        n="$(git rev-list --count "$base"..refs/jarvis-server/server)"
        if [ "$n" = 0 ]; then echo "No new commits on the server."; else
            echo "$n commit(s) from the server:"
            git log --format='  %h %ad %s' --date=format:'%Y-%m-%d %H:%M' "$base"..refs/jarvis-server/server
            if git diff --binary "$base" refs/jarvis-server/server | git apply --reject --whitespace=nowarn; then
                echo "Applied to the working tree (not committed)."
            else
                echo "Did not apply cleanly: the parts that did not fit lie next to the files as *.rej, merge them by hand."
            fi
            on_server "cd '$dir' && git tag -f fetched HEAD >/dev/null"
            echo "Marked as fetched on the server; the next deploy-server.sh takes it along again."
        fi
        memory
        ;;
    memory) memory ;;
    *) sed -n '2,17p' "$0"; exit 2 ;;
esac

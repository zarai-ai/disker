#!/bin/sh
# Package launcher | MIT
# Source-safe compatibility launcher; operational code and in-file self-tests
# are in src/tool.py. CPython 3.8+ at /usr/bin/python3; Linux required.
# Execute this file. Sourcing is refused without exiting the calling shell.
# All shell options, traps, environment changes and exec stay in a subshell.
# Research applied: GNU Bash's exec replaces its current shell; isolate first.
# Citation: https://www.gnu.org/software/bash/manual/bash.html
(
    set -eu
    rc=0
    trap 'rc=$?; printf "%s [ERROR] ENDING | launcher exit=%s\n" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" "$rc" >&2' 0
    trap 'exit 130' INT
    trap 'exit 143' TERM
    case "${0##*/}" in
        tool|inspect-drive.sh) ;;
        *) printf '%s\n' 'tool launcher: execute this file; do not source it.' >&2; exit 13 ;;
    esac
    case "$0" in
        */*) tool_dir=${0%/*} ;;
        *) tool_dir=. ;;
    esac
    tool_engine="$tool_dir/tool.py"
    if [ ! -r "$tool_engine" ]; then
        printf '%s\n' 'tool launcher: src/tool.py is missing; keep the repository or package together.' >&2
        exit 12
    fi
    if [ ! -x /usr/bin/python3 ]; then
        printf '%s\n' 'tool launcher: install CPython 3.8+ at /usr/bin/python3 before running this tool.' >&2
        exit 12
    fi
    exec /usr/bin/python3 -I "$tool_engine" "$@"
)

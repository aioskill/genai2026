#!/usr/bin/env bash
set -euo pipefail
umask 077

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

runner_path=$(readlink -f -- "${BASH_SOURCE[0]}")
maintenance_dir=$(dirname -- "$runner_path")
export RSYSLOG_SERVER_ID=${RSYSLOG_SERVER_ID:?Set RSYSLOG_SERVER_ID to one gateway inventory entry}
export RSYSLOG_MODE=${RSYSLOG_MODE:-check}
[[ $RSYSLOG_SERVER_ID =~ ^[A-Za-z0-9][A-Za-z0-9_.-]*$ ]] || fail "Invalid RSYSLOG_SERVER_ID."
[[ $RSYSLOG_MODE == check || $RSYSLOG_MODE == repair ]] ||
    fail "RSYSLOG_MODE must be check or repair."

claude_bin=${RSYSLOG_CLAUDE_BIN:-claude}
command -v "$claude_bin" >/dev/null || fail "Claude Code CLI not found. Set RSYSLOG_CLAUDE_BIN."
for dependency in jq flock timeout; do
    command -v "$dependency" >/dev/null || fail "Required command is missing: $dependency."
done

state_home=${XDG_STATE_HOME:-$HOME/.local/state}
export RSYSLOG_STATE_DIR="$state_home/rsyslog-maintenance/$RSYSLOG_SERVER_ID"
export RSYSLOG_TOOL_GUARD="$maintenance_dir/guard-tool.sh"
mkdir -p -- "$RSYSLOG_STATE_DIR"
exec 9>"$RSYSLOG_STATE_DIR/run.lock"
flock -n 9 || fail "An rsyslog check is already running for $RSYSLOG_SERVER_ID."

agent=$(jq -cn --rawfile prompt "$maintenance_dir/rsyslog-maintenance.md" '
    {"rsyslog-maintenance": {description: "Check and recover one rsyslog service.", $prompt}}
')
mcp_config=$(jq -cn --arg url "${SRE_SERVER_URL:-http://127.0.0.1:8000/mcp}" '
    {mcpServers: {"sre-gateway": {type: "http", $url}}}
')
settings='{"hooks":{"PreToolUse":[{"hooks":[
    {"type":"command","command":"bash \"$RSYSLOG_TOOL_GUARD\"","timeout":5,"onFailure":"block"}
]}]}}'
schema='{"type":"object","additionalProperties":false,"required":["status","summary"],
"properties":{"status":{"enum":["healthy","recovered","needs_attention"]},
"summary":{"type":"string"}}}'

status_tool=mcp__sre-gateway__get_service_status
journal_tool=mcp__sre-gateway__read_journal_logs
allowed_tools=("$status_tool" "$journal_tool")
if [[ $RSYSLOG_MODE == repair ]]; then
    allowed_tools+=(mcp__sre-gateway__start_systemd_service)
fi

prompt="Check server ID $RSYSLOG_SERVER_ID and unit rsyslog.service. Current mode: $RSYSLOG_MODE."
cd "$maintenance_dir"
result=$(timeout --kill-after=10s 180s "$claude_bin" -p "$prompt" \
    --agent rsyslog-maintenance --agents "$agent" \
    --strict-mcp-config --mcp-config "$mcp_config" \
    --setting-sources "" --settings "$settings" --tools "" \
    --disable-slash-commands --no-session-persistence \
    --permission-mode dontAsk --permission-prompts none \
    --allowedTools "${allowed_tools[@]}" \
    --output-format json --json-schema "$schema") || fail "Claude maintenance run failed (exit $?)."

summary=$(jq -ce '
    select(.is_error == false)
    | (.structured_output // (.result | fromjson?))
    | select(.status == "healthy" or .status == "recovered" or .status == "needs_attention")
    | select(.summary | type == "string" and length > 0)
' <<< "$result") || fail "Claude returned no valid maintenance result."
printf '%s\n' "$summary"
jq -e '.status != "needs_attention"' <<< "$summary" > /dev/null

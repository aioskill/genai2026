#!/usr/bin/env bash
set -euo pipefail

deny() {
    printf '%s\n' "$*" >&2
    exit 2
}

tool_call=$(cat)
if ! jq -e --arg server "${RSYSLOG_SERVER_ID:?}" '
    .tool_input as $input
    | $input.server_id == $server and (
        if .tool_name == "mcp__sre-gateway__get_service_status" then
            $input == {server_id: $server, service_name: "rsyslog.service"}
        elif .tool_name == "mcp__sre-gateway__read_journal_logs" then
            $input == {
                server_id: $server, unit_name: "rsyslog.service",
                since: "1 hour ago", priority: "info", lines: 60
            }
        elif .tool_name == "mcp__sre-gateway__start_systemd_service" then
            $input == {server_id: $server, service_name: "rsyslog.service", dry_run: false}
        else
            false
        end
    )
' <<< "$tool_call" > /dev/null; then
    deny "Tool call is outside the configured rsyslog maintenance scope."
fi

if [[ $(jq -r '.tool_name' <<< "$tool_call") != mcp__sre-gateway__start_systemd_service ]]; then
    exit 0
fi

[[ ${RSYSLOG_MODE:-check} == repair ]] || deny "This run is in check mode."
exec 8>"${RSYSLOG_STATE_DIR:?}/start.lock"
flock 8
last_start=0
if [[ -f "$RSYSLOG_STATE_DIR/last-start" ]]; then
    last_start=$(<"$RSYSLOG_STATE_DIR/last-start")
    [[ $last_start =~ ^[0-9]{1,12}$ ]] || deny "Invalid time in the rsyslog maintenance state."
fi
now=$(date +%s)
(( now - 10#$last_start >= 3600 )) ||
    deny "An rsyslog start was already attempted in the last hour."
printf '%s\n' "$now" > "$RSYSLOG_STATE_DIR/last-start"

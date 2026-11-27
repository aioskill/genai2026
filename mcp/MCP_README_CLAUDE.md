# Use a custom MCP server from Claude Code

Connect the Claude CLI to the existing [Linux SRE MCP Gateway](ex2_patching/README.md).
The exercise calls `list_managed_servers`, which reads the gateway's YAML inventory
without opening an SSH connection or changing a host.

## 1. Start the gateway

Install the [gateway dependencies](ex2_patching/README.md#install), install Claude
Code, and sign in before running the test prompt.

From the repository root:

```bash
./mcp/ex2_patching/start_server.sh --port 8765
```

Keep that terminal open. The launcher serves Streamable HTTP at
`http://127.0.0.1:8765/mcp` for this exercise. The endpoint is unauthenticated
and bound to loopback. Use the checked-in lab inventory for the exercise.

## 2. Register the gateway in Claude Code

Run these commands from the repository root in a second terminal.

```bash
claude mcp add --scope local --transport http sre-gateway http://127.0.0.1:8765/mcp
claude mcp list
claude
```

Claude Code stores the local registration for this project in `~/.claude.json`.
Look for a connected server in `claude mcp list` or run `/mcp` in the session.
[Claude Code MCP documentation](https://code.claude.com/docs/en/mcp)

### Allow all tools from the gateway

To allow Claude Code to call every tool exposed by `sre-gateway` without its usual
permission prompts, add the following to `.claude/settings.local.json` at the
repository root. If the file exists, append the rule to `permissions.allow`.

```json
{
  "permissions": {
    "allow": ["mcp__sre-gateway__*"]
  }
}
```

Add one rule per server. To apply the rules across projects, use
`~/.claude/settings.json`. [Claude Code settings scopes](https://code.claude.com/docs/en/settings)

For a one-session approval, launch Claude Code from the repository root with:

```bash
claude --allowedTools 'mcp__sre-gateway__*'
```

The gateway still enforces its own SSH and tool restrictions.
[Claude Code MCP permission rules](https://code.claude.com/docs/en/permissions#mcp)

## 3. Call a tool and verify the result

Send this prompt in Claude Code:

> Use the `list_managed_servers` MCP tool from `sre-gateway` with no arguments.
> Call that tool only and report the server IDs and tags it returns.

With the checked-in inventory, expect `sa01`, `sa02`, and `sa03`, each tagged
`env:staging`. In the gateway terminal, look for the log message
`MCP method call: list_managed_servers(no arguments)`. That line confirms the
gateway executed the tool.

If Claude Code reports a connection error, confirm the gateway terminal is still
running and the registered URL ends in `:8765/mcp`. Reopen the session after
editing its configuration.

## 4. Schedule rsyslog maintenance with Claude Code

This exercise uses `rsyslog.service`, a Linux service that collects and routes log
messages. Choose one lab host in the gateway inventory where rsyslog is installed.
If rsyslog is down, Claude reads messages about it from the systemd journal.

```mermaid
flowchart TD
    Timer["systemd timer, every 15 minutes"] --> Agent["Launch the Claude Code agent"]
    Agent --> Status{"MCP checks rsyslog status"}
    Status -->|Running| Healthy["Report healthy"]
    Status -->|Stopped or failed| Logs["MCP reads recent journal entries"]
    Status -->|Check failed| Attention["Report needs attention"]
    Logs -->|Repair enabled and logs support a start| Start["MCP starts rsyslog once"]
    Logs -->|Otherwise| Attention
    Start --> Verify{"MCP verifies the service is running"}
    Verify -->|Start succeeded and service is running| Recovered["Report recovered"]
    Verify -->|Otherwise| Attention
```

### Run one check

Keep the gateway running while the agent operates. Use Claude Code 2.1.319 or
newer and sign in as the account that will run the timer. The runner also uses
Bash, `jq`, `flock`, and `timeout`.
Provide the ID of an enabled inventory entry that runs rsyslog.

From the repository root, replace `sa01` with the desired inventory ID:

```bash
RSYSLOG_SERVER_ID=sa01 SRE_SERVER_URL=http://127.0.0.1:8765/mcp \
  bash mcp/ex2_patching/maintenance/run.sh
```

The default mode, `check`, reads status and logs. To enable recovery, set
`RSYSLOG_MODE=repair`. The gateway's SSH user needs journal read access and, in
repair mode, permission to run the gateway's noninteractive sudo command
`/usr/bin/systemctl start rsyslog.service` on this node. Use an existing scoped
grant for that command or have the service administrator provision one.

The runner loads only the configured MCP gateway for the session. A Claude Code
hook enforces the selected node, unit, and tool arguments. Recovery is limited
to one start attempt per node per hour. The lock and last-attempt timestamp
are stored under `${XDG_STATE_HOME:-~/.local/state}/rsyslog-maintenance/`.
Each run prints a JSON result with `healthy`, `recovered`, or `needs_attention`.
An unresolved issue or a run error exits nonzero.

### Run every 15 minutes

Install the user timer from the repository root:

```bash
maintenance_dir="$PWD/mcp/ex2_patching/maintenance"
unit_dir="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
mkdir -p "$HOME/.local/bin" "$HOME/.config/rsyslog-maintenance" "$unit_dir"
ln -s "$maintenance_dir/run.sh" "$HOME/.local/bin/rsyslog-maintenance"
install -m 0644 "$maintenance_dir"/rsyslog-maintenance.{service,timer} "$unit_dir/"
(umask 077
 cat > "$HOME/.config/rsyslog-maintenance/runner.env" <<EOF
RSYSLOG_SERVER_ID=sa01
RSYSLOG_MODE=check
RSYSLOG_CLAUDE_BIN=$(command -v claude)
SRE_SERVER_URL=http://127.0.0.1:8765/mcp
EOF
)
```

Set the inventory ID and URL in `runner.env` to match your gateway. Set
`RSYSLOG_MODE=repair` when the check has been verified and the node is approved for
unattended service starts. Then load and start the timer:

```bash
systemctl --user daemon-reload
systemctl --user enable --now rsyslog-maintenance.timer
systemctl --user start rsyslog-maintenance.service
journalctl --user -u rsyslog-maintenance.service -n 30 --no-pager
systemctl --user list-timers rsyslog-maintenance.timer
```

For checks while logged out, the account's systemd user manager and the gateway
both need to stay running. On a host configured to allow it, a system
administrator can enable user lingering. Stop future checks with
`systemctl --user disable --now rsyslog-maintenance.timer`.

[Claude Code headless mode](https://code.claude.com/docs/en/headless) ·
[Claude Code tool hooks](https://code.claude.com/docs/en/hooks) ·
[systemd timers](https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html)

## 5. Remove the registration and stop the gateway

Exit Claude Code and remove the local registration:

```bash
claude mcp remove --scope local sre-gateway
```

Press Ctrl+C in the gateway terminal once the agent and any scheduled checks
have finished or been disabled.

# Linux SRE MCP Gateway

From `mcp/ex2_patching`, install dependencies with `python -m pip install -r requirements.txt`,
review `server/config.yaml`, and start the gateway:

```bash
./start_server.sh
```

The default Streamable HTTP endpoint is `http://127.0.0.1:8000/mcp`.

Review the checked-in staging inventory, SSH user, pinned `known_hosts_path`, and path restrictions
before connecting to managed hosts.

## Playbooks

`execute_playbook` runs `ansible-playbook` on the gateway machine against the selected servers.
A playbook must be in `playbooks/` and listed in `approved_playbooks`. `extra_vars` is rejected,
and `sudo` is used only if the playbook itself declares `become`. Review a playbook before
approving it. Optional gateway settings: `ansible_playbook_path` and `playbook_timeout_seconds`.

## Error handling

Tool failures are returned as the standard MCP error envelope with `status: "error"`, a stable error code, and a safe message. Invalid targeting, unknown servers, denied paths, SSH failures, timeouts, and disabled mutations are handled without terminating the MCP server. Unexpected failures are logged with an `error_id` that can be given to the operator.

The current implementation exposes the read-only fleet, file, systemd, user, security, and approved-playbook discovery tools. Mutating tools default to dry-run previews; production scheduling, durable audit persistence, and privileged wrapper commands must be completed before enabling destructive operations.

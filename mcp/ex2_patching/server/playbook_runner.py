"""Run approved Ansible playbooks on the gateway against fleet nodes."""
from __future__ import annotations

import logging
import os
import re
import shlex
import subprocess
import tempfile
from pathlib import Path

from pydantic import BaseModel

from .config import Server, Settings
from .core import GatewayError, result_for, select_nodes

PLAYBOOK_DIR = Path(__file__).resolve().parent.parent / "playbooks"
DEFAULT_ANSIBLE_BIN = "/opt/ansible-venv/bin/ansible-playbook"
DEFAULT_TIMEOUT_SECONDS = 1800
MAX_OUTPUT_CHARS = 100_000
RECAP_PATTERN = re.compile(
    r"^(\S+)\s+:\s+ok=\d+\s+changed=\d+\s+"
    r"unreachable=(\d+)\s+failed=(\d+)",
    re.MULTILINE,
)


class HostVars(BaseModel):
    """Connection variables for one inventory host."""

    ansible_host: str
    ansible_port: int
    ansible_user: str
    ansible_ssh_common_args: str


class HostGroup(BaseModel):
    hosts: dict[str, HostVars]


class Inventory(BaseModel):
    all: HostGroup


def resolve_playbook(settings: Settings, name: str) -> Path:
    """Return the path of an approved playbook stored on the gateway."""
    if not name:
        raise GatewayError("INVALID_PLAYBOOK", "playbook_name is required")
    if name not in settings.raw.get("approved_playbooks", []):
        raise GatewayError(
            "PLAYBOOK_NOT_APPROVED", f"Playbook is not approved: {name}"
        )
    path = (PLAYBOOK_DIR / name).resolve()
    if path.parent != PLAYBOOK_DIR or not path.is_file():
        raise GatewayError(
            "INVALID_PLAYBOOK", f"Playbook not found in playbooks/: {name}"
        )
    return path


def _ssh_options(settings: Settings) -> str:
    timeout = int(settings.gateway.get("ssh_connect_timeout_seconds", 10))
    options = ["-o", "BatchMode=yes", "-o", f"ConnectTimeout={timeout}"]
    if settings.ssh.get("strict_host_key_checking", True):
        options += ["-o", "StrictHostKeyChecking=yes"]
    known_hosts = settings.ssh.get("known_hosts_path")
    if known_hosts:
        path = Path(known_hosts).expanduser()
        options += ["-o", f"UserKnownHostsFile={path}"]
    return shlex.join(options)


def build_inventory(settings: Settings, nodes: list[Server]) -> Inventory:
    """Build an inventory limited to the selected nodes."""
    user = settings.gateway.get("ssh_user", "mcp-agent")
    ssh_options = _ssh_options(settings)
    hosts = {}
    for node in nodes:
        hosts[node.id] = HostVars(
            ansible_host=node.host,
            ansible_port=node.port,
            ansible_user=user,
            ansible_ssh_common_args=ssh_options,
        )
    group = HostGroup(hosts=hosts)
    return Inventory(all=group)


def _execute(
    settings: Settings, playbook: Path, inventory: Inventory
) -> subprocess.CompletedProcess:
    binary = settings.gateway.get("ansible_playbook_path", DEFAULT_ANSIBLE_BIN)
    timeout = int(
        settings.gateway.get(
            "playbook_timeout_seconds", DEFAULT_TIMEOUT_SECONDS
        )
    )
    environment = dict(os.environ)
    environment["ANSIBLE_STDOUT_CALLBACK"] = "ansible.builtin.default"
    environment["ANSIBLE_HOST_KEY_CHECKING"] = str(
        settings.ssh.get("strict_host_key_checking", True)
    )
    environment["ANSIBLE_NOCOLOR"] = "1"
    with tempfile.TemporaryDirectory() as directory:
        inventory_path = Path(directory) / "inventory.json"
        content = inventory.model_dump_json()
        inventory_path.write_text(content)
        argv = [binary, "-i", str(inventory_path), str(playbook)]
        command = shlex.join(argv)
        logging.getLogger("sre_gateway.audit").info(
            "Playbook execution", extra={"command": command}
        )
        try:
            return subprocess.run(
                argv,
                capture_output=True,
                text=True,
                timeout=timeout,
                env=environment,
                stdin=subprocess.DEVNULL,
            )
        except subprocess.TimeoutExpired as exc:
            raise GatewayError(
                "PLAYBOOK_TIMEOUT", f"Playbook exceeded {timeout} seconds"
            ) from exc
        except OSError as exc:
            raise GatewayError("PLAYBOOK_EXECUTION_FAILED", str(exc)) from exc


def _node_result(counts: tuple[int, int] | None) -> dict:
    if counts == (0, 0):
        return {"status": "success"}
    if counts is None:
        code, message = "PLAYBOOK_FAILED", "No result; see data.output"
    elif counts[0]:
        code, message = "NODE_UNREACHABLE", "Node unreachable"
    else:
        code, message = "PLAYBOOK_FAILED", "A task failed; see data.output"
    return {"status": "error", "error": {"code": code, "message": message}}


def parse_recap(output: str, nodes: list[Server]) -> dict:
    """Map each selected node to its outcome in the PLAY RECAP."""
    counts = {}
    for host, unreachable, failed in RECAP_PATTERN.findall(output):
        counts[host] = (int(unreachable), int(failed))
    results = {}
    for node in nodes:
        node_counts = counts.get(node.id)
        results[node.id] = _node_result(node_counts)
    return results


def run_playbook(
    settings: Settings,
    playbook: Path,
    server_id: str | None,
    tags: list[str] | None,
) -> dict:
    """Run a playbook and return per-node status with Ansible output."""
    selector, nodes = select_nodes(settings, server_id, tags)
    inventory = build_inventory(settings, nodes)
    completed = _execute(settings, playbook, inventory)
    results = parse_recap(completed.stdout, nodes)
    response = result_for(selector, nodes, results)
    output = completed.stdout + completed.stderr
    response["data"] = {
        "playbook_name": playbook.name,
        "exit_code": completed.returncode,
        "output": output[-MAX_OUTPUT_CHARS:],
    }
    if completed.returncode and response["status"] == "success":
        response["status"] = "error"
    return response

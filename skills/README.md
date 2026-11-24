# Agent Skills in Codex and Claude

Use the same release-notes skill in the Codex CLI, Claude Code, and optionally Claude chat.
For the terminal exercises, install and sign in to the CLI you plan to use, then run the shell
commands from the root of this repository.

## 1. Read the skill

A skill packages a repeatable workflow. The agent uses its name and description to decide if it
fits a task, then reads the full instructions when the skill is selected. This is called
*progressive disclosure*. A skill can also include scripts, reference material, and templates
that the agent uses when the workflow calls for them. [Agent Skills specification](https://agentskills.io/specification)

Open [draft-release-notes/SKILL.md](draft-release-notes/SKILL.md). It has two parts.

- **YAML frontmatter** between the `---` lines gives the skill a `name` and a `description`. Match
  the lowercase, hyphenated name to the directory. Use the description to say what the skill
  does and when it applies.
- **Markdown instructions** define the workflow. This example takes a supplied change list,
  writes customer-facing bullets, and omits empty sections.

The sample lives under `skills/` as a teaching example. Copy its directory into the discovery
path for the tool you want to use.

## 2. Install and invoke it in Codex

From the repository root, run these shell commands.

```bash
mkdir -p .agents/skills
cp -R skills/draft-release-notes .agents/skills/
codex
```

At the **Codex prompt**, enter `/skills` to find the skill, or type `$` and select
`draft-release-notes`. Send this prompt. [OpenAI guide to building skills](https://learn.chatgpt.com/docs/build-skills)

```text
$draft-release-notes Added CSV invoice export, fixed timezone display on invoice dates,
and refactored internal logging.
```

## 3. Install and invoke it in Claude Code

From the repository root, run these shell commands.

```bash
mkdir -p .claude/skills
cp -R skills/draft-release-notes .claude/skills/
claude
```

At the **Claude Code prompt**, type `/` and look for `draft-release-notes`, or send the
command below. The text following the command supplies the changes.
[Anthropic Claude Code skills guide](https://code.claude.com/docs/en/skills)

```text
/draft-release-notes Added CSV invoice export, fixed timezone display on invoice dates,
and refactored internal logging.
```

## 4. Check the result and test automatic selection

The wording can vary. Expect two customer-facing bullets, with the logging refactor and the
empty breaking-changes section omitted.

```markdown
## Release notes

### Improvements

- Export invoices as CSV files.

### Fixes

- Fixed the timezone display on invoice dates.
```

In a fresh session in each tool, send the following prompt to try automatic selection. Check
that the output follows the same structure and preserves the supplied details. If automatic
selection misses, confirm that explicit invocation works and adjust the description to match
the language your team uses.

```text
Draft customer-facing release notes from these changes. Added CSV invoice export,
fixed timezone display on invoice dates, and refactored internal logging.
```

Try two more cases in fresh sessions. Send “Draft customer-facing release notes” with no
changes and look for a request for the change list. Send “Explain what a CSV file is” and
look for a plain explanation. This checks whether the description is too broad.

## 5. Try the same skill in Claude chat

From the repository root, package the example with the skill directory at the top of the ZIP.

```bash
cd skills
zip -r ../draft-release-notes.zip draft-release-notes
cd ..
```

1. In Claude, enable **Create and edit files** (also called **Code execution and file creation**)
   in **Settings → Capabilities** if your account exposes that setting.
2. Open **Plugins** in the sidebar, or **Customize → Skills** on accounts with the earlier
   layout. Use the create or upload option to upload the ZIP, then enable the skill.
3. In a new chat, send the natural-language prompt from step 4. You can also ask Claude to
   use your `draft-release-notes` skill by name.

The menu layout and upload access depend on your account and organization settings.
[Claude skills help](https://support.claude.com/en/articles/12512180-use-skills-in-claude)
· [Claude Plugins layout](https://support.claude.com/en/articles/17740565-manage-plugins-skills-and-connectors-from-one-plugins-page)

## Install scope and portability

| Scope | Codex CLI | Claude Code |
| --- | --- | --- |
| One repository | `.agents/skills/<name>/SKILL.md` | `.claude/skills/<name>/SKILL.md` |
| Your local projects | `~/.agents/skills/<name>/SKILL.md` | `~/.claude/skills/<name>/SKILL.md` |
| Explicit invocation | `$<name>` | `/<name>` |

For an exercise, keep one source in `skills/` and refresh the installed copies when you edit
it. For a team rollout, check the relevant project skill directories into version control.
If the skill is missing, check the install scope, the exact spelling of `SKILL.md`, and the
YAML frontmatter, then start a fresh session from the repository root.

For a skill that works in both tools, start with `name`, `description`, and Markdown
instructions. Refer to supporting files by paths relative to the skill folder. Add
product-specific configuration only when you need it. For instance, Claude Code can set
`disable-model-invocation: true` in frontmatter for manual use, while Codex provides
`policy.allow_implicit_invocation: false` in `agents/openai.yaml`.
[Codex skill configuration](https://learn.chatgpt.com/docs/build-skills#optional-metadata)
· [Claude Code invocation controls](https://code.claude.com/docs/en/skills#control-who-invokes-a-skill)

For your own skill, pick a workflow you already repeat and define its inputs, steps, and
expected result. You can write the file directly or ask Codex’s built-in `$skill-creator` to
draft it. Try an explicit invocation, a matching prompt, and an unrelated prompt before
sharing it. [OpenAI skill creation guide](https://learn.chatgpt.com/docs/build-skills#create-a-skill)

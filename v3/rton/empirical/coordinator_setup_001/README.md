# TEMPO coordinator setup 001

Status: blocked before registration. T3 Code v0.1.13 on Windows was inspected locally. No workflow ID, definition path, input schema, or run ID was allocated. No worker was started.

## Installed registration and scope

The packaged server exposes a durable workflow runtime through the Labs Workflows switch. Its loader watches the server-wide `workflows` directory under the T3 home. `T3CODE_WORKFLOWS` is a server process override for the entire directory or a single file. The loader accepts `.ts`, `.mts`, `.js`, and `.mjs` definitions and evaluates `T3.workflow(name, options, body)` at module load. The CLI manages runs. The bundled Workflows editor exposes definition save and delete.

The installed definition option allowlist has no project binding. A definition in the server-wide registry can explicitly pin every new agent to project `b1bd2999-8e6e-4452-9b65-a2a094eb82b2` at `C:\Users\arpit\Desktop\fcie` via the agent step's `project` field. That field selects the thread's project and workspace. It does not limit which files the agent may access.

The worker step exposes `workspace`, `runtimeMode`, and `interactionMode`. It has no per-worker filesystem allowlist or tool allowlist. The installed Codex adapter defaults `approval-required` to read-only with user approval, and `auto-accept-edits` and `auto` to workspace-write. Read-only can still read protected files. Workspace-write can write outside a worker's assigned files within the project. Prompt instructions and post-run hashes cannot enforce either restriction. Registering a project ID in an agent step therefore cannot meet the requested contract.

## Supported run controls

These are CLI forms from the installed help. They require an actual registered name or existing run ID.

```text
t3 workflow start <workflow> --key <idempotency-key> --input <json>
t3 workflow list
t3 workflow show <run> --json
t3 workflow questions
t3 workflow signal --run <run> --wait <wait> <json>
t3 workflow resume <run>
t3 workflow cancel <run> --reason <reason>
```

There is no CLI pause subcommand. A definition can wait on a signal or ask an owner question at a checkpoint, and the CLI can resume a paused failed step. A cooperative pause would need to be implemented in the definition. CLI registration is unavailable in this build. The installed loader or definition editor handles registration.

## Conditions for setup to proceed

Use a supported worker execution boundary with explicit allowed reads and writes, and verify that protected paths cannot be read or written before dispatch. An isolated staging workspace containing only approved fixtures is one option if the owner separately authorizes it and the runtime can enforce isolation. A server restart or a registry path override would not supply these permissions. A Codex worker smoke test also needs approval for provider traffic or a verified local provider under the setup's no-network constraint.

The installation inspection used the packaged server modules identified as WorkflowRuntime, WorkflowAgentThreads, workflowAgent, workflow, and the Codex adapter, plus `t3 --version` and workflow CLI help. The project phase and authorization state came from the setup brief. This setup did not inspect real payloads, alter historical records, or start a research objective or any schedule.

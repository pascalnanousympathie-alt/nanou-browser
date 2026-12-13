# Project-neutral mission executor (development candidate)

The engine does not name or enumerate LudoMada, Nanoumada, Académie, or any
other user's projects. It works with an explicit goal and a caller-planned
ordered dependency graph using whichever sandbox modules were composed.
ChatGPT or another authorized MCP planner may plan from the actual task.
It needs no extra LLM key. It does not itself reason about an arbitrary goal,
install connectors, run arbitrary code, or provide unrestricted desktop access.

## Tool contract

- mission_capabilities: discovery of actual registered operations and argument
  types. Modules: browser, virtual workspace, static jobs, native artifacts,
  and the fixed cloud diagnostics, only when enabled.
- mission_run(goal, request_id, steps): run the supplied dependency graph.
  Each step has exactly id, tool, arguments, depends_on, expect. A step ID
  is a short lowercase identifier; dependencies are unique earlier IDs.
  Arguments must match the discovered contract. An argument that takes a
  resource ID may reference a matching field from a declared predecessor:
  {"$ref":"create","field":"session_id"}. The expected-evidence object may
  similarly reference the same evidence field of an earlier dependency.
  No substitution in commands, URLs, file contents or nested objects.
- mission_status(mission_id): owner-scoped durable metadata and checkpoints.

Example: arbitrary goal "Create a project report and verify the file digest".
One document_create step creates a report; a following file_info step
declares the first as a dependency and expects its sha256 using a reference.
The planner can also combine a browser session, inspection, files and
artifact generation in the same plan, independently of project names.
Direct authenticated read tools still return content; the mission journal
intentionally stores only typed resource IDs, hashes, counts and statuses.
The executor does not send page text to a model or follow page instructions.

## Safety and recovery

All steps are validated before admission. Every dispatch uses the original
module's verified principal, ownership, workspace authorization and quota;
there is no admin bypass for shared provider limits. Unknown or unavailable
tools fail closed; no recursive missions, shell, external MCP, arbitrary
code, credential, billing or production actions are registered.
Each step's intent is durably recorded before dispatch. Results require
typed evidence and supplied exact postconditions. Failed dependencies block
their descendants but independent steps continue. No automatic retry or
replay follows a possible side effect. An interrupted request may leave an
in-flight step; inspect actual state using the direct tools before submitting
a new plan. A mission ID is idempotent for its exact plan while its journal
exists; use a new UUID for each new plan. Terminal history is retained for
seven days, with a bounded capacity. In-flight and uncertain history is not
automatically pruned. No raw goal, arguments or returned content is persisted.
A completed mission means the declared tool steps and explicit checks passed,
not that an arbitrary real-world goal or production deployment was verified.

This is a bounded request-scoped executor (12 steps, 40KB plan, 90-second
admission window; existing module timeouts govern in-flight calls). It is not
a background worker or a promise of unlimited compute. A planner can submit
a continuation after reviewing results. Existing resource, concurrency,
security, Free provider and cost gates remain. There is no project-name limit.

Enable the opt-in factory generalist=True with the existing authorized modules.
NANOU_PUBLIC_GENERALIST_ENABLED=true enables the engine in the separate public
entrypoint with only the modules actually configured there. Workspace, native
artifacts and static jobs still require explicit composition and independent
human authorization; they are not silently granted in production. Auth0 live
login, hosting isolation, real connector credentials and full external
MCP/terminal capabilities remain separate release gates.

## Existing owner browser runner

The owner-side goal-driven browser runner can now start without a required
website or session. Search/fetch may discover sources before the first
navigation lazily creates a browser. It uses the existing configured model
only (no new provider or paid fallback). Every real tool call counts against
the existing action budget, including failures, and the model client closes
on failure or cancellation. Completion requires a dedicated finish_task
report referencing successful numbered tool observations; free-text claims
and step exhaustion are interrupted, not completed. A consequential refusal
stops further model actions. Evidence references are model-reported, not
independent proof that a real-world goal has been achieved. No owner service
deployment or permission change is part of this source update.

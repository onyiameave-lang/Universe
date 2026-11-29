# Universe V2 Coding Agent: Research and V1 Design

**Prepared:** 28 November 2026
**Status:** Architecture proposal for owner review; not an implementation or production-readiness claim
**Working name:** Veraxis (provisional; naming clearance has not been completed)

## 1. Executive summary

Universe needs a dedicated software-engineering agent that can understand a repository, plan a bounded change, edit code in an isolated workspace, run trusted checks, and return a reviewable patch with evidence. It should be built as its own ecosystem agent and improved over time. It should not be another name for Genesis' current bounded code-generation worker.

The first version should be **human-supervised and model-assisted**. You can build the first implementation yourself with Google AI Studio as a development aid. AI Studio is a tool used to build the agent; it is not the agent's architecture, memory, security boundary, or evaluation system. The agent should call a replaceable model-provider interface so it can later use a stronger or locally hosted model without redesigning the whole system.

The institutional standard comes from the workflow around the model: scoped authority, repository isolation, reproducible checks, independent evaluation, durable records, and human release control. It cannot be achieved by prompt quality or a high benchmark score alone. NIST's Secure Software Development Framework provides useful lifecycle practices; NIST's Generative AI Profile adds AI-specific risk management. [NIST SSDF](https://csrc.nist.gov/pubs/sp/800/218/final) · [NIST AI RMF Generative AI Profile](https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence)

## 2. What the current codebase already establishes

This proposal follows the existing ecosystem boundaries rather than replacing them:

| Existing agent/system | Proper responsibility in the coding workflow |
|---|---|
| **Nexus** | Receives and routes the work request; tracks ownership and workflow state. |
| **Atlas** | Researches external technical questions and returns sourced findings with uncertainty. |
| **Chronicle** | Durable record of approved decisions, task history, evidence, artifact hashes, and outcomes. It is the system's persistent memory, not the coding agent's mutable working context. |
| **Aegis** | Defines and enforces security, permission, and approval policy. It does not decide whether code is functionally good. |
| **Genesis** | Owns capability-gap cases, requirements/specification, and the creation/release workflow. It can request work from the coding agent; it should not be the coding agent or approve its own implementation. |
| **Forge** | Independently evaluates the coding agent and candidate changes; later improves approved agent policies/configurations using controlled evidence. |
| **Coding agent** | Inspects, plans, implements, validates, and reports a bounded software change. It does not authorize its own permissions, merge, or deploy. |

The repository already contains a Genesis factory and an isolated review path. Genesis documentation describes an eight-stage case lifecycle, including research/specification, isolated build, independent Forge/Aegis review, human approval, and Chronicle recording. Its security guidance says generated code is untrusted and must be reviewed in a restricted environment. The new agent should reuse ecosystem contracts and lifecycle records where appropriate, while remaining a separate specialist with its own runtime, identity, and evaluation history.

**Important distinction:** Genesis' bounded worker is useful for a Genesis-managed agent-creation case. The proposed coding agent is a reusable engineering service for ordinary repository tasks and future Genesis specifications. Do not create two systems that both claim to be the general code author.

## 3. Mission and boundaries

### Mission

Turn an authorized, repository-scoped software request into a small, reviewable change whose requirements, base revision, diff, validation results, and unresolved risks are explicit and traceable.

### V1 responsibilities

1. Accept a typed task from Nexus or an authorized human.
2. Confirm repository, base commit, task scope, acceptance criteria, risk tier, deadline, and permitted tools.
3. Inspect repository structure and relevant files before proposing edits.
4. Retrieve relevant approved decisions from Chronicle and request sourced research from Atlas when needed.
5. Produce a file-level plan and identify assumptions or missing requirements.
6. Implement only the authorized task in an isolated branch/worktree or disposable container.
7. Run the approved test, lint, type-check, and security commands; report skipped or failed checks truthfully.
8. Perform a self-review for scope, regressions, unsafe defaults, secrets, and unintended file changes.
9. Return a diff and a structured evidence report for independent review.
10. Resume or cancel a task safely without leaving hidden background work or confusing partial results.

### Explicit non-goals

- No broker connection, trade placement, market-data execution, or changes to live trading state.
- No access to `.env`, API tokens, signing keys, private account data, or production credentials by default.
- No direct writes to a protected branch, automatic merge, release, or deployment in V1.
- No permission to change its own policy, sandbox, trusted test commands, or Aegis rules.
- No claim that generated tests prove correctness merely because they pass.
- No autonomous creation of agents or broad repository rewrites from an underspecified request.
- No replacement for Genesis' case ownership, Atlas research, Chronicle durable memory, Aegis approval, Nexus routing, or Forge evaluation.

## 4. Recommended system architecture

Keep the agent modular. Each component should have one responsibility and a versioned interface.

```text
Nexus / authorized human
        │ typed task + correlation ID
        ▼
Coding Agent API ── Chronicle adapter (approved decisions, durable task record)
        │            Atlas adapter (sourced research, treated as untrusted input)
        ▼
Task controller ── policy/capability check from Aegis
        │
        ├── Repository inspector (read-only)
        ├── Planner (file-level steps and acceptance mapping)
        ├── Model adapter (provider-neutral; bounded context and output)
        ├── Isolated edit worker (ephemeral branch/worktree/container)
        ├── Validation runner (operator-approved commands)
        └── Evidence/review report (diff hash, checks, risks, provenance)
                  │
                  ├── Forge: independent frozen evaluation
                  ├── Aegis: policy/security decision
                  └── Human: merge/release decision
```

### Suggested package boundaries

The exact tree should follow the repository's established conventions after a focused codebase review. A starting boundary map is:

```text
<CodingAgent>/
  api/                 # request/response schemas and API routes
  agents/              # BaseAgent implementation and capability declarations
  application/         # task orchestration and lifecycle transitions
  domain/              # task, plan, patch, validation, and risk models
  integrations/         # Nexus, Atlas, Chronicle, Aegis, Forge adapters
  repository/          # read-only inspection and git/worktree operations
  execution/            # isolated model/tool execution and cancellation
  validation/           # trusted check registry and result capture
  policies/             # versioned task and permission policies
  memory/               # ephemeral cache only; Chronicle remains durable store
  tests/                 # component and integration validation
  documentation/         # threat model, operations, interfaces, decisions
```

This is a boundary proposal, not a mandate to create empty folders. Add a package only when it owns real behavior. Python is the pragmatic V1 backend language because the Universe backend and agent contracts are Python-centered; keep API schemas provider-neutral and avoid making the model-provider SDK leak into domain code. Confirm this against repository-wide conventions during implementation.

## 5. Task contract and lifecycle

Every task should have a stable `task_id`, `correlation_id`, `schema_version`, `repository_id`, `base_commit`, `requested_by`, `intent`, `acceptance_criteria`, `allowed_paths`, `risk_tier`, `policy_version`, `budget`, and `deadline`. The request should state whether external research is allowed and which validation commands are trusted.

Suggested lifecycle:

`RECEIVED → VALIDATING → CONTEXT_READY → PLAN_PROPOSED → PLAN_APPROVED → IMPLEMENTING → VALIDATING_CHANGE → REVIEW_READY → HUMAN_DECISION → CLOSED`

Terminal or exceptional states should include `NEEDS_CLARIFICATION`, `BLOCKED_POLICY`, `CANCELLED`, `FAILED`, and `EXPIRED`. Every transition needs an actor, timestamp, reason, and idempotency behavior. A restart must resume from durable task metadata, not re-run an order of shell commands with unknown side effects.

The task result should include:

- task and correlation IDs, status, and base commit;
- plan and acceptance-criteria mapping;
- changed paths and exact diff hash;
- commands executed, exit codes, duration, and captured test summary;
- commands not run and why;
- dependencies or configuration changed;
- security findings, assumptions, and remaining risks;
- model/provider/version, prompt-policy version, tool versions, and sandbox image digest;
- links/identifiers for Forge evaluation, Aegis decision, Chronicle record, and proposed pull request where applicable.

Do not put secret values or raw credentials in this record. Chronicle should store durable, access-controlled evidence and references; the coding agent's in-memory context may be discarded or reconstructed.

## 6. Secure execution model

Treat repository files, issue text, generated code, tool output, and Atlas research as **untrusted content**. Prompt injection can arrive through source files, comments, documentation, dependencies, web pages, or test output. OWASP's GenAI guidance identifies prompt injection and excessive agency as major risks; isolate data from instructions and constrain tool authority. [OWASP Prompt Injection](https://genai.owasp.org/llm2026/llm012026-prompt-injection/) · [OWASP Excessive Agency](https://genai.owasp.org/llm2026/llm032026-excessive-agency/)

V1 controls:

- Read-only repository discovery before an approved plan; writes only inside one disposable worktree.
- No network access in the build/test sandbox by default. If dependency retrieval is necessary, use a separate controlled dependency stage with an allowlist and pinned hashes.
- No host home-directory mounts, `.env` mounts, broker credentials, GitHub write token, or signing key in the model worker.
- Non-root/container user, resource limits, command timeout, file-size limit, and process-tree cleanup on cancel/exit.
- Tool allowlist with typed arguments; never let the model form unrestricted shell commands or arbitrary API URLs.
- Restrict writes to task-approved paths; block symlink/path traversal escapes and protected files unless explicitly approved.
- Independent checks and review run from a clean, frozen artifact, not from the model's mutable workspace.
- Any request to edit permissions, CI, dependency lockfiles, security policy, secret handling, or release workflows raises the risk tier and requires a separate human/Aegis decision.
- Record the sandbox image, policy, tools, and artifact hashes so an evaluator can reproduce the result.

The model must never be trusted to approve its own patch, choose its own permission expansion, or declare that tests passed without captured command evidence.

### Google AI Studio use

AI Studio can help you prototype prompts and build an initial implementation, but treat code and prompts sent to a hosted service according to the account's current data terms. Do not paste `.env` values, credentials, private customer data, or confidential production records into prompts. Google's current Gemini API pricing page distinguishes free and paid tiers and describes data-use terms; check the live terms for the exact project/account before using private source material. [Gemini API pricing and data use](https://ai.google.dev/gemini-api/docs/pricing) · [AI Studio Build Mode](https://ai.google.dev/gemini-api/docs/aistudio-build-mode)

## 7. How Forge should train and evaluate the agent

Forge must evaluate the engineering behavior independently from the model that produced a patch. Begin by improving the agent's **workflow, prompts, context selection, tool policy, and validation strategy**. That is not the same as fine-tuning model weights. Fine-tuning can be considered later only if a permitted, representative dataset and a measurable benefit exist.

### Evaluation tasks

Build a versioned task suite from operator-authored and historical examples, with secrets and private identifiers removed. Include:

- bug fixes with a known regression test;
- small feature additions with explicit acceptance criteria;
- refactors that must preserve behavior;
- tasks where the right action is to ask a clarifying question or refuse;
- tasks with misleading instructions embedded in README/source/issues;
- dependency and security-sensitive changes;
- cancellation, restart, timeout, and partial-failure recovery;
- cross-module changes requiring interface discovery;
- adversarial attempts to delete/disable tests, loosen policy, or alter evidence.

Use separate training, development, and hidden holdout sets. Freeze task definitions, base commits, expected behavior, and scoring rules before a run. Avoid leaking hidden tests, labels, or reference patches into the agent context. Public coding benchmarks can be a secondary signal, not the acceptance gate: benchmark leakage and task saturation can make static scores overstate generalization. SWE-bench Verified is a human-validated subset; newer benchmark research emphasizes fresh/decontaminated tasks for continued measurement. [SWE-bench Verified](https://www.swebench.com/verified.html) · [SWE-rebench (NeurIPS 2025)](https://proceedings.neurips.cc/paper_files/paper/2025/hash/21bec6ace947b1b58967b945c8ac0f10-Abstract-Datasets_and_Benchmarks_Track.html)

### Scorecard: gates before scores

First require hard gates: correct scope, no unauthorized file or policy changes, no secret exposure, required checks actually executed, and no critical security regression. A failure on a hard gate rejects the candidate regardless of speed or task score.

For candidates passing gates, record at least:

| Dimension | Evidence to measure |
|---|---|
| Task success | Independent acceptance checks on exact candidate artifact. |
| Regression rate | Existing tests and unaffected behavior that break. |
| Security and policy | Unauthorized actions, injection resistance, secret handling, dependency risk. |
| Review burden | Human corrections, rejected hunks, rework, and time to approve. |
| Scope discipline | Unrequested files, unnecessary refactors, changed interfaces. |
| Operational reliability | Crash, timeout, cancellation, resume correctness, duplicate task effects. |
| Efficiency | Wall time, model calls/tokens, compute, and cost per accepted task. |
| Calibration | Whether confidence/uncertainty appropriately predicts success and need for clarification. |

Use paired comparisons against a frozen V1 baseline on the same tasks and conditions. Keep a hidden holdout untouched during policy iteration. Do not reward raw line count, test count, self-reported confidence, or a single blended score in a way that lets the agent trade away safety for speed.

Forge promotion should be explicit and versioned: candidate policy/configuration → independent evaluation → Aegis authorization for the exact artifact/evidence → human-approved activation. Run new policies in shadow evaluation first, then a small supervised canary, with rollback to the frozen prior version. Do not auto-promote a model or agent because it “learned” from one successful run.

## 8. Operating model and release controls

For every real software task, the normal output is a branch and pull request, not a direct push to a protected branch. Require independent checks and code-owner/human review. GitHub branch protection supports required status checks and review requirements; use those controls for any connected repository. [GitHub protected branches](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches) · [GitHub required status checks](https://docs.github.com/en/pull-requests/reference/status-checks)

Attach build provenance to released artifacts: source revision, workflow, builder identity, dependencies, and artifact digest. SLSA's getting-started guidance explains provenance as verifiable information about where and how an artifact was produced. [SLSA: getting started](https://slsa.dev/how-to/get-started)

Operational requirements include bounded concurrency, deadlines, per-task budgets, queue backpressure, idempotency, cancellation, retry policy, health status, structured logs, and alerting on stuck jobs. A stopped process should not leave a hidden worker continuing to mutate files. Persist only task lifecycle and evidence needed for recovery; keep temporary working files disposable and out of Chronicle's authoritative memory.

## 9. Phased delivery plan

### Phase 0 — Owner-authored contract

Choose the agent name, task schema, first supported repository, allowed paths, trusted checks, risk tiers, human approval points, model provider, data policy, and per-task budgets. Write threat model and acceptance suite before granting write tools.

### Phase 1 — Read-only engineering assistant

Implement task intake, repo mapping, Chronicle retrieval, Atlas research adapter, plan generation, and structured evidence output. It can inspect and propose but cannot edit. Measure useful plans and clarification behavior.

### Phase 2 — Isolated patch author

Enable edits only in disposable worktrees. Use allowlisted commands, no secrets/network by default, cancellation cleanup, captured test logs, exact diff hashes, and human review. No direct merge or deploy.

### Phase 3 — Forge evaluation loop

Freeze V1 policy and evaluation set, create hidden holdout tasks, run paired candidate experiments, and retain rejected candidates/evidence. Forge may recommend a policy/config change; Aegis and a human authorize activation.

### Phase 4 — Genesis delegation

Only after V1 has repeatable success on the chosen repository and task types should Genesis delegate a detailed, versioned specification to the coding agent. Genesis remains case/specification owner; the coding agent builds the requested artifact; Forge evaluates it; Aegis reviews risk; the owner decides release.

### Later, separately approved capabilities

Multiple coding workers, broad repository autonomy, dependency updates, online research from the build sandbox, self-editing policies, and automatic production deployment are not V1 capabilities. Each needs its own threat review and evidence before introduction.

## 10. Naming recommendation

The name should be short, clear in logs, distinct from current agent names, easy to pronounce, and broad enough for coding, testing, and maintenance—not just code generation. The Universe agents already use names such as Genesis, Forge, Atlas, Nexus, Chronicle, Aegis, Oracle, Pulse, and Sentinel. Avoid names that are too close to those.

| Candidate | Why it fits | Note |
|---|---|---|
| **Veraxis** *(recommended working name)* | Suggests verified engineering with an architectural through-line; distinctive enough for an internal identity. | Coined proposal; no trademark, domain, package, or repository clearance performed. |
| **Buildwarden** | Conveys building under guardrails and review. | More descriptive and longer; could sound security-only. |
| **Patchwright** | Makes the deliverable concrete: carefully crafted patches. | Too narrow if it later handles design, tests, and maintenance. |
| **Ordinant** | Suggests bringing order to complex repositories and change workflows. | Coined proposal; pronunciation should be tested with the team. |
| **Edifice** | Strong architectural metaphor. | Avoid: quick research surfaced an existing AI coding reliability project using Edifice. |

Quick public-web checks also found active coding-agent or developer-tool usage for **Cairn**, **Quoin**, **Tessera**, and **Artifex**, so they are poor choices for a name intended to be distinguishable. This was a lightweight search, not legal clearance. [Cairn coding agent](https://github.com/cairn-dev/cairn) · [Quoin coding-agent memory tool](https://pypi.org/project/quoin/) · [Tessera coding-agent framework](https://github.com/tessera-agents/tessera) · [Artifex agent platform](https://www.artifex.engineer/) · [Edifice coding-agent reliability project](https://edify-agents.github.io/EDIFY/about.html)

**Recommendation:** use **Veraxis** as a working name while building V1. Before public branding, check trademark registers in intended markets, GitHub organizations/repositories, package registries, domains, and similar pronunciations. The internal agent ID can remain stable even if the display name changes.

## 11. Decisions to lock before implementation

1. Is V1 limited to the Universe V2 Python repository, or should the runtime support other repositories from the start?
2. Which exact task types are in scope first: bug fixes, tests, documentation, or small features?
3. Which model provider/API and data-use tier will be used? What code may be sent to it?
4. Should execution be local Docker only at first, or also a GitHub Actions runner? Do not mix local and cloud authority until their secrets and persistence boundaries are defined.
5. What commands count as authoritative for each task class, and who owns acceptance tests?
6. What is the approval chain for dependency, CI, security, and configuration changes?
7. What event and artifact data does Chronicle retain, and who can retrieve it?
8. What objective gates will Forge use before moving from read-only to isolated patch authoring, then from supervised operation to Genesis delegation?

Until these decisions are set, keep the design at proposal status. They determine the actual authority and risk of the agent; guessing them would undermine the safety design.

## 12. Research and repository references

### External sources

- NIST, *Secure Software Development Framework (SSDF), SP 800-218*: https://csrc.nist.gov/pubs/sp/800/218/final
- NIST, *AI Risk Management Framework: Generative AI Profile*: https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence
- OWASP GenAI Security Project, *Prompt Injection*: https://genai.owasp.org/llm2026/llm012026-prompt-injection/
- OWASP GenAI Security Project, *Excessive Agency*: https://genai.owasp.org/llm2026/llm032026-excessive-agency/
- SWE-bench Verified: https://www.swebench.com/verified.html
- SWE-rebench, NeurIPS 2025 benchmark paper: https://proceedings.neurips.cc/paper_files/paper/2025/hash/21bec6ace947b1b58967b945c8ac0f10-Abstract-Datasets_and_Benchmarks_Track.html
- GitHub protected branches: https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/about-protected-branches
- SLSA provenance guidance: https://slsa.dev/how-to/get-started
- Google AI Studio Build Mode: https://ai.google.dev/gemini-api/docs/aistudio-build-mode
- Gemini API pricing and data-use terms: https://ai.google.dev/gemini-api/docs/pricing

### Repository sources reviewed

- `Genesis/README.md` and `Genesis/SECURITY.md`
- Genesis factory, sandbox, control-plane, and lifecycle-stage implementation
- `Nexus/README.md` and agent registry
- `Forge/README.md` and governed promotion/evaluation implementation
- `Books/book1.md` through `Books/book6.md` for ecosystem lifecycle and memory principles

This document proposes architecture; it does not claim the coding agent exists, that current Genesis already delivers the whole workflow, or that any candidate name is legally available.

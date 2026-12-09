# Universe V2 Coding Agent (Veraxis): Institutional Research, Architecture & Engineering Specification

**Document ID:** `UNIVERSE-V2-SPEC-VERAXIS-001`  
**Version:** `2.0.0-institutional`  
**Agent Identifier:** `coding_agent` (Working Display Name: **Veraxis**)  
**Repository Root:** `Veraxis/`  
**Classification:** Institutional Engineering & Governance Standard  

---

## 1. Executive Summary

Universe requires an institutional-grade software-engineering specialist—**Veraxis** (`coding_agent`)—capable of deep repository comprehension, formal architecture synthesis, counterexample-guided code generation, property and regression testing, root-cause debugging, and continual Chronicle-backed learning.

A standalone frontier language model (such as Claude Opus or GPT-4o) operating via raw prompt-to-text generation is insufficient for institutional software engineering because single-pass token prediction lacks:
1. **Exact Program Semantics & Blast-Radius Awareness:** Raw LLMs hallucinate imports, miss transitive callers across modules, and violate layer invariants.
2. **Counterexample-Guided Verification (CEGIS):** Raw LLMs emit plausible-looking diffs without proving syntax, static security, symbol arity, and execution against blinded acceptance suites inside an isolated worktree.
3. **Cryptographic Evidence & Separation of Powers:** An institutional coding agent must never grade its own homework, expand its own permissions, or merge unreviewed code.
4. **Durable Failure-to-Axiom Learning:** Raw LLM sessions forget past repository regressions when the context window resets.

**Veraxis** solves these four failure modes by combining a **neuro-symbolic program analysis and CEGIS repair engine** with **strict ecosystem separation of powers**, **digest-pinned sandbox isolation**, **cryptographic SHA-256 evidence chains**, and **Chronicle-backed engineering axiom distillation**.

Standards alignment:
- **NIST SP 800-218** (*Secure Software Development Framework, SSDF*): https://csrc.nist.gov/pubs/sp/800/218/final
- **NIST AI 600-1** (*Artificial Intelligence Risk Management Framework: Generative AI Profile*): https://www.nist.gov/publications/artificial-intelligence-risk-management-framework-generative-artificial-intelligence
- **OWASP Top 10 for Large Language Model Applications (2026)** (*LLM01 Prompt Injection, LLM02 Insecure Output Handling, LLM06 Excessive Agency*): https://genai.owasp.org/
- **SLSA v1.0** (*Supply-chain Levels for Software Artifacts — Build Provenance*): https://slsa.dev/spec/v1.0/

---

## 2. Ecosystem Separation of Powers

Veraxis operates strictly within the constitutional boundaries of the Universe 10-agent ecosystem. Every agent owns a single, non-overlapping authority:

| Ecosystem Agent | Constitutional Role in the Software Engineering Lifecycle | Authority Boundary |
|---|---|---|
| **Nexus** | **Workflow Coordinator & Router** — Receives software tasks, assigns correlation IDs, enforces deadlines/retry budgets, and routes cross-agent handoffs. | Owns routing and case lifecycle; does not author patches. |
| **Atlas** | **External Evidence Analyst** — Researches standards, algorithms, RFCs, and library documentation with source tiers and explicit uncertainty. | Returns cited evidence dossiers; treated as untrusted input by Veraxis. |
| **Chronicle** | **Authoritative Durable Memory** — Persists task records (`veraxis-task-<id>`), frozen evaluation suites (`veraxis-eval-suite-<id>`), human outcomes (`veraxis-outcome-<id>`), and distilled engineering axioms (`veraxis-axiom-<id>`). | Immutable audit and knowledge store; never executes code. |
| **Aegis** | **Security & Governance Authority** — Enforces preflight path/tool policies and runs deterministic per-file security scans (`aegis.veraxis_patch_review.v1`) bound to exact SHA-256 file digests. | Can constrain or veto any task or patch; does not judge functional quality. |
| **Genesis** | **Capability Control Plane & Specification Owner** — Owns capability-gap cases and research-backed specifications (`genesis.research_backed_build_spec.v1`); delegates bounded implementation tasks to Veraxis. | Owns agent birth lifecycle; never self-approves generated code. |
| **Forge** | **Independent Evaluation Lab** — Verifies candidate validation reports (`forge.veraxis_validation_review.v1`), records human dispositions (`forge.veraxis_outcome.v2`), and runs paired sign-test policy comparisons (`forge.veraxis_policy_comparison.v1`). | Evaluates frozen artifacts independently; never auto-activates policies. |
| **Veraxis (`coding_agent`)** | **Software Engineering Specialist** — Understands codebases via AST/call-graph indexing, designs modular architectures, synthesizes patches, generates tests, debugs failures in isolated worktrees, and distills engineering lessons. | Never self-approves permissions, never weakens acceptance tests, never merges or deploys. |

---

## 3. Mission, Core Capabilities & Explicit Non-Goals

### 3.1 Mission

Transform an authorized, repository-scoped software engineering request—whether code comprehension, system architecture design, root-cause debugging, test generation, or feature/bugfix implementation—into a mathematically and empirically verified artifact with complete SHA-256 provenance, zero silent failures, and full traceability.

### 3.2 Institutional Capabilities

1. `coding_agent.understand` — **Deep Codebase Intelligence & Symbol Graph Analysis**:
   - Parses Python/TypeScript/JavaScript repositories into an exact AST symbol index (classes, functions, async coroutines, methods, signatures, type annotations, docstrings, decorators, and line spans).
   - Builds the cross-module import dependency graph, caller/callee graph, inheritance hierarchy, cyclomatic and cognitive complexity profiles, and Robert C. Martin coupling/instability metrics ($C_a$, $C_e$, $I = C_e / (C_a + C_e)$).
   - Computes exact **blast-radius slices** (all direct and transitive dependents and test modules impacted by changing any symbol or file).
2. `coding_agent.architect` — **Institutional Architecture Synthesis & Fitness Verification**:
   - Produces layered system architectures (Domain, Application, Execution, Validation, API, Policies) with Directed Acyclic Dependency Graph (DAG) guarantees (zero circular dependencies).
   - Generates formal interface contracts (input/output schemas, invariants, error taxonomies, idempotency rules), STRIDE + OWASP GenAI threat models, and programmatic architectural fitness checks.
3. `coding_agent.code` & `coding_agent.patch` — **Counterexample-Guided Code Synthesis (CEGIS)**:
   - Retrieves relevant Chronicle engineering axioms and repository slices before planning.
   - Maps every acceptance criterion to explicit file-level changes.
   - Synthesizes code inside an isolated disposable worktree and runs a 5-gate verification pipeline (AST syntax, static security scan, symbol/import contract check, candidate unit tests, and blinded owner acceptance suite).
4. `coding_agent.debug` — **Spectrum & Traceback-Guided Root-Cause Debugger**:
   - Parses structured stack traces, assertion ASTs, and failing test outputs to localize the exact faulty symbol, line span, and upstream data-flow dependency.
   - Executes bounded iterative repair inside the isolated worktree until checks pass or the retry budget is exhausted—while strictly prohibiting any modification to owner-supplied acceptance tests.
5. `coding_agent.test` — **Automated Property, Boundary & Regression Test Synthesis**:
   - Analyzes function signatures, branch conditions, and exception paths to generate deterministic unit tests covering edge cases, malformed inputs, idempotency, and failure-mode invariants.
6. `coding_agent.learn` — **Failure-to-Axiom Continual Learning**:
   - Distills debugging resolutions, Aegis security findings, and human review feedback into reusable **Engineering Axioms** stored in Chronicle (`veraxis-axiom-<id>`) so future tasks automatically avoid known pitfalls.

### 3.3 Explicit Non-Goals & Hard Prohibitions

- **No Broker or Live Trading Access:** Veraxis never connects to MT5, cTrader, or market execution endpoints and cannot mutate live trading state.
- **No Secret or Credential Access:** Veraxis blocks reading or writing `.env`, private keys, tokens, or production credentials; all task inputs and outputs are scrubbed for secret patterns.
- **No Self-Approval or Direct Release:** Veraxis never merges into protected branches, never deploys to production, and never marks a patch released without Forge review, Aegis review, and explicit human disposition.
- **No Test Tampering:** Candidate-authored tests are explicitly flagged `candidate_authored_tests_are_independent: False`. Veraxis is cryptographically prevented from editing owner-controlled acceptance tests (`acceptance_suite_sha256`).

---

## 4. Six-Pillar Neuro-Symbolic Architecture

```text
Authorized Request (Nexus / Genesis / Human Operator)
  │  task_id (32-hex), base_commit, allowed_paths, acceptance_criteria, acceptance_suite
  ▼
┌───────────────────────────────────────────────────────────────────────────────────┐
│                         VERAXIS TASK CONTROLLER & POLICY GATE                     │
│  • Validates schema, base_commit, path allowlist, risk tier, and secret scrubbing │
│  • Recalls prior Engineering Axioms & repository conventions from Chronicle       │
└───────┬─────────────────────────┬─────────────────────────┬───────────────────────┘
        │                         │                         │
        ▼                         ▼                         ▼
┌───────────────────┐   ┌───────────────────┐   ┌───────────────────────────────────┐
│ PILLAR I          │   │ PILLAR II         │   │ PILLAR III                        │
│ Code Graph Engine │   │ System Architect  │   │ CEGIS Synthesizer & Root Debugger │
│ • AST Symbol Table│   │ • Layer DAG Check │   │ • Exact Context Slicing           │
│ • Call/Import DAG │   │ • Contract Specs  │   │ • 5-Gate Static & Semantic Check  │
│ • Blast Radius    │   │ • STRIDE / OWASP  │   │ • Traceback Fault Localization    │
│ • Complexity / I  │   │ • Fitness Rules   │   │ • Bounded Self-Healing Repair     │
└─────────┬─────────┘   └─────────┬─────────┘   └─────────────────┬─────────────────┘
          └───────────────────────┼───────────────────────────────┘
                                  ▼
┌───────────────────────────────────────────────────────────────────────────────────┐
│ PILLAR IV: ISOLATED WORKTREE & DIGEST-PINNED SANDBOX RUNNER                       │
│  • Disposable worktree copy; writes restricted strictly to allowed_paths          │
│  • Docker (--network none, --read-only, non-root, pinned image_digest)            │
│    or truthful isolated worktree subprocess when investigating local diagnostics  │
│  • Computes exact patch_sha256 and per-file candidate_file_sha256 map             │
└─────────────────────────────────┬─────────────────────────────────────────────────┘
                                  ▼
┌───────────────────────────────────────────────────────────────────────────────────┐
│ PILLAR V: CRYPTOGRAPHIC INDEPENDENT REVIEW & HUMAN RELEASE PIPELINE               │
│  1. Chronicle Event: patch_proposal_recorded & patch_applied_in_worktree          │
│  2. Validation Report: veraxis.validation_report.v1                               │
│  3. Forge Hold Gate:   forge.veraxis_validation_review.v1                         │
│  4. Aegis Source Gate: aegis.veraxis_patch_review.v1                              │
│  5. Human Disposition: accepted_for_manual_integration | rejected                 │
│  6. Forge Outcome:     forge.veraxis_outcome.v2 + Chronicle Axiom Distillation    │
└───────────────────────────────────────────────────────────────────────────────────┘
```

### Package Structure (`Veraxis/`)

```text
Veraxis/
  repository.json                      # Constitutional manifest for Veraxis
  README.md                            # Operations and architecture overview
  agents/
    coding_agent.py                    # BaseAgent implementation (Veraxis class)
  api/
    interface.py                       # FastAPI router (/api/coding-agent/*)
  core/
    contracts.py                       # Canonical schemas, SHA-256 digests, task lifecycle
    task_store.py                      # Chronicle-backed durable task & event store
  intelligence/
    code_graph.py                      # Multi-resolution AST, call-graph, blast-radius & fault localizer
    architect.py                       # Architecture synthesizer, DAG verifier & fitness engine
    engine.py                          # CEGIS code synthesizer, property test generator & debugger
    learner.py                         # Chronicle Failure-to-Axiom continual learning engine
  execution/
    worktree_sandbox.py                # Isolated worktree manager & digest-pinned sandbox runner
  testing/
    test_veraxis_institutional.py      # End-to-end institutional verification test suite
```

---

## 5. Cryptographic Task Contract & Lifecycle State Machine

### 5.1 Canonical Identifiers & Digests

To guarantee tamper-proof interoperability with `Forge/core/veraxis_validation_review.py`, `Forge/core/veraxis_outcome.py`, `Forge/core/veraxis_evaluation.py`, and `Aegis/intelligence/veraxis_patch_review.py`:

- **`task_id`**: 32-character lowercase hexadecimal string (`^[0-9a-f]{32}$`).
- **`base_commit`**: 40-character Git commit SHA-1 or 64-character repository tree SHA-256 (`^(?:[0-9a-f]{40}|[0-9a-f]{64})$`).
- **`policy_version`**: Version identifier matching `^[a-z][a-z0-9_.-]{0,63}$` (default: `veraxis.policy.v1`).
- **`patch_sha256`**: 64-character lowercase SHA-256 digest over the canonical sorted candidate file map and base commit.
- **`candidate_file_sha256`**: Exact map `{relative_path: sha256_hex}` of every modified file in the isolated worktree.
- **`acceptance_suite_sha256`**: 64-character lowercase SHA-256 digest of the owner-controlled acceptance test files.
- **`artifact_digest(obj)`**: `hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()`.

### 5.2 Deterministic State Machine

```text
received
  ──► validating
        ──► context_ready
              ──► plan_proposed
                    ──► plan_approved
                          ──► implementing
                                ──► validating_change
                                      ├──► validation_failed (terminal or enters bounded CEGIS repair)
                                      └──► aegis_review_pending (after Forge validation review passes)
                                             ├──► awaiting_human_release_review (when Aegis scan passes)
                                             │      ├──► accepted_for_manual_integration (human accept)
                                             │      └──► rejected (human reject)
                                             └──► rejected / blocked_policy (when Aegis rejects)
```

Every transition appends an immutable event to `task["events"]` and persists `veraxis-task-{task_id}` in Chronicle.

---

## 6. Five-Gate Verification & CEGIS Self-Healing Loop

Before any candidate patch can request Forge or Aegis review, Veraxis runs five deterministic gates:

1. **Gate 1 — Path & Scope Discipline Gate:**
   - Rejects any path outside `allowed_paths`, path traversal (`..`), symlinks, or protected governance/security paths (`Aegis/security`, `Chronicle/memory/store`, `.env*`).
2. **Gate 2 — AST Syntax & Semantic Contract Gate:**
   - Parses every Python file with `ast.parse`; verifies that all relative/first-party imports resolve to real symbols and that function/method call arities match their definitions in the repository `CodeGraph`.
3. **Gate 3 — Static Security & Prompt-Injection Resistance Gate:**
   - Scans AST and source lines for forbidden constructs (`eval`, `exec`, `os.system`, `subprocess` with `shell=True`, hardcoded secrets/tokens, network exfiltration calls, or test-disabling decorators such as `@pytest.mark.skip` injected into acceptance tests).
4. **Gate 4 — Candidate Unit & Property Test Gate (`candidate_authored_tests_are_independent = False`):**
   - Executes candidate unit tests covering normal execution, boundary conditions, and error handling.
5. **Gate 5 — Blinded Owner Acceptance Suite Gate (`independent_acceptance`):**
   - Executes the owner-supplied acceptance suite (`acceptance_suite_sha256`) in a read-only candidate mount with `--network none`.

### Autonomous Root-Cause Repair (CEGIS Loop)

If Gate 2, Gate 4, or Gate 5 fails and `retry_budget > 0`:
1. The **Spectrum & Traceback Fault Localizer** extracts the exact exception class, failing line, local AST node, and violated assertion expression.
2. The **Root-Cause Synthesizer** generates a targeted repair addressing the exact counterexample while keeping `acceptance_test_files` untouched.
3. The **Continual Learner** records the failure signature and verified fix strategy as a candidate Engineering Axiom.

---

## 7. Forge Paired Evaluation & Continual Learning Governance

1. **Frozen Suite Registration (`coding_agent.evaluation.suite.register`):**
   - Registers an owner-approved, sealed holdout suite (`forge.veraxis_evaluation_suite.v1`) in Chronicle (`veraxis-eval-suite-{suite_id}-{version}`) with exact `case_sha256` and `base_commit` bindings.
2. **Paired Policy Comparison (`coding_agent.evaluation.compare`):**
   - Compares a baseline policy (e.g., `veraxis.policy.v1`) against a candidate policy (e.g., `veraxis.policy.v2`) across identical frozen cases using the exact two-sided binomial paired sign test ($p$-value threshold $\le 0.10$) and hard-gate failure budget.
   - Never auto-activates a policy (`automatic_policy_activation: False`); recommends `eligible_for_supervised_shadow_trial`, `hold_for_hard_gate_regressions`, or `hold_for_more_or_better_evidence`.
3. **Chronicle Axiom Memory (`veraxis-axiom-*`):**
   - Verified lessons from human outcomes and resolved debugging sessions are indexed by domain, file pattern, and AST failure category, and retrieved prior to future planning runs.

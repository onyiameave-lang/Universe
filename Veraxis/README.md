# Veraxis — Institutional Software Engineering Agent (`coding_agent`)

Veraxis is the Universe ecosystem's dedicated software engineering specialist (`domain: software_engineering`).

## Core Capabilities

- **Codebase Comprehension (`coding_agent.understand`)**: Multi-resolution AST symbol indexing, cross-module import & call graphs, cyclomatic/cognitive complexity analysis, Robert C. Martin coupling/instability metrics, and blast-radius slicing.
- **System Architecture Design (`coding_agent.architect`)**: Layered package architecture synthesis, Directed Acyclic Dependency Graph (DAG) verification, interface contract generation, STRIDE + OWASP GenAI threat modeling, and architectural fitness functions.
- **Counterexample-Guided Code Synthesis (`coding_agent.code` / `coding_agent.patch`)**: Context-exact AST slicing, 5-gate verification, isolated worktree execution, and SHA-256 cryptographic patch binding.
- **Root-Cause Debugging (`coding_agent.debug`)**: Spectrum and traceback-guided fault localization with bounded self-healing repair inside isolated worktrees.
- **Automated Property & Boundary Testing (`coding_agent.test`)**: Synthesizes deterministic unit tests covering edge cases, exception branches, and contract invariants.
- **Chronicle Continual Learning (`coding_agent.learn`)**: Distills debugging fixes, Aegis findings, and human review outcomes into reusable Engineering Axioms stored in Chronicle.

## Governance & Safety Invariants

1. **Zero Self-Approval**: Every patch requires independent Forge validation review (`forge.veraxis_validation_review.v1`), Aegis per-file security review (`aegis.veraxis_patch_review.v1`), and explicit human release disposition (`forge.veraxis_outcome.v2`).
2. **Test Integrity**: Candidate-authored tests are marked `candidate_authored_tests_are_independent: False`. Owner-supplied acceptance suites (`acceptance_suite_sha256`) are read-only and cannot be modified by Veraxis.
3. **Isolation**: All edits occur in disposable worktrees restricted to `allowed_paths`; validation executes in a digest-pinned `--network none` container sandbox (or explicitly labeled local worktree diagnostic mode when Docker is absent).

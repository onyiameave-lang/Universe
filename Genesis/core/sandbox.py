"""Container-backed certification for generated Genesis candidates.

No host-process fallback is permitted: if Docker or the pinned sandbox image is
unavailable, certification is unavailable and the candidate cannot be released.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
import textwrap
import time
from pathlib import Path, PurePosixPath
from typing import Any, Dict, List


MAX_FILES = 128
MAX_FILE_BYTES = 256_000
MAX_TOTAL_BYTES = 2_000_000


class Sandbox:
    def __init__(self, eco_root: Path):
        self.eco_root = Path(eco_root).resolve()

    def certify(self, files: Dict[str, str], module_name: str,
                class_name: str) -> Dict[str, Any]:
        report: Dict[str, Any] = {
            "certified": False,
            "checks": {},
            "stage_failed": None,
            "isolation": "docker_no_network_read_only_candidate_mount",
        }
        docker = shutil.which("docker")
        image = os.getenv("GENESIS_SANDBOX_IMAGE", "universe-genesis-sandbox:latest").strip()
        if not docker:
            report.update(status="unavailable", stage_failed="docker_unavailable",
                          error="Docker is required; host subprocess fallback is disabled.")
            return report
        if not image:
            report.update(status="unavailable", stage_failed="sandbox_image_missing",
                          error="GENESIS_SANDBOX_IMAGE is not configured.")
            return report
        if not isinstance(files, dict) or not files or len(files) > MAX_FILES:
            report.update(status="rejected", stage_failed="artifact_limits",
                          error=f"Candidate must contain 1..{MAX_FILES} files.")
            return report

        total_bytes = 0
        for rel, content in files.items():
            if not isinstance(rel, str) or not isinstance(content, str):
                report.update(status="rejected", stage_failed="artifact_path_validation",
                              error="Candidate paths and contents must be strings.")
                return report
            path = PurePosixPath(rel.replace("\\", "/"))
            size = len(content.encode("utf-8"))
            total_bytes += size
            if path.is_absolute() or ".." in path.parts or not path.parts:
                report.update(status="rejected", stage_failed="artifact_path_validation",
                              error=f"Unsafe candidate path: {rel!r}.")
                return report
            if size > MAX_FILE_BYTES or total_bytes > MAX_TOTAL_BYTES:
                report.update(status="rejected", stage_failed="artifact_size_limit",
                              error="Candidate source exceeds configured size limits.")
                return report

        with tempfile.TemporaryDirectory(prefix="genesis_candidate_") as tmp:
            repo = Path(tmp) / "Candidate"
            repo.mkdir()
            for rel, content in files.items():
                target = (repo / Path(rel.replace("\\", "/"))).resolve()
                if not target.is_relative_to(repo.resolve()):
                    report.update(status="rejected", stage_failed="artifact_path_validation",
                                  error=f"Candidate path escapes its isolated directory: {rel!r}.")
                    return report
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_text(content, encoding="utf-8")
            for folder in ("agents", "testing", "memory", "constitutional", "core"):
                package = repo / folder
                package.mkdir(parents=True, exist_ok=True)
                init = package / "__init__.py"
                if not init.exists():
                    init.write_text("", encoding="utf-8")

            probe_path = repo / ".genesis_probe.py"
            if ".genesis_probe.py" in files:
                report.update(status="rejected", stage_failed="reserved_path",
                              error="Candidate uses a reserved sandbox probe path.")
                return report
            probe_path.write_text(self._probe_script(module_name, class_name), encoding="utf-8")

            first = self._run_container(
                docker, image, repo, ["python", ".genesis_probe.py"]
            )
            report["checks"]["import_and_run"] = first
            if not first.get("ok"):
                report.update(status=first.get("status", "failed"), stage_failed="import_and_run")
                return report

            test_files = sorted(rel for rel in files if rel.startswith("testing/test_") and rel.endswith(".py"))
            acceptance_files = sorted(rel for rel in files if rel.startswith("testing/acceptance_test_") and rel.endswith(".py"))
            if not test_files:
                report.update(status="blocked", stage_failed="independent_tests_missing",
                              error="A candidate test module under testing/test_*.py is required.")
                return report
            second = self._run_container(
                docker, image, repo,
                ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", *test_files],
            )
            report["checks"]["unit_tests"] = second
            if not second.get("ok"):
                report.update(status=second.get("status", "failed"), stage_failed="unit_tests")
                return report

            if not acceptance_files:
                report.update(status="blocked", stage_failed="independent_acceptance_missing",
                              error="Operator-supplied testing/acceptance_test_*.py files are required for release review.")
                return report
            independent = self._run_container(
                docker, image, repo,
                ["python", "-m", "pytest", "-q", "-p", "no:cacheprovider", *acceptance_files],
            )
            report["checks"]["acceptance_tests"] = independent
            if not independent.get("ok"):
                report.update(status=independent.get("status", "failed"), stage_failed="acceptance_tests")
                return report

            report.update(status="complete", certified=True, stage_failed=None)
            return report

    def _run_container(self, docker: str, image: str, repo: Path,
                       command: List[str], timeout: float = 45.0) -> Dict[str, Any]:
        started = time.monotonic()
        args = [
            docker, "run", "--rm",
            "--network", "none",
            "--read-only",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--pids-limit", "64",
            "--memory", "256m",
            "--cpus", "1",
            "--user", "65534:65534",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
            "--mount", f"type=bind,source={repo.resolve()},target=/workspace,readonly",
            "--workdir", "/workspace",
            "--env", "PYTHONDONTWRITEBYTECODE=1",
            image,
            *command,
        ]
        # Do not inherit credentials, proxy settings, or host Python paths.
        env = {"PATH": os.defpath, "SYSTEMROOT": os.getenv("SYSTEMROOT", "")}
        try:
            proc = subprocess.run(args, capture_output=True, text=True,
                                  timeout=timeout, env=env, check=False)
            return {
                "ok": proc.returncode == 0,
                "status": "complete" if proc.returncode == 0 else "failed",
                "returncode": proc.returncode,
                "stdout": proc.stdout[-2000:],
                "stderr": proc.stderr[-2000:],
                "seconds": round(time.monotonic() - started, 2),
            }
        except subprocess.TimeoutExpired:
            return {"ok": False, "status": "failed", "returncode": -1,
                    "error": f"container timeout after {timeout}s",
                    "seconds": round(time.monotonic() - started, 2)}
        except Exception as exc:
            return {"ok": False, "status": "unavailable", "returncode": -1,
                    "error": f"container runner failed: {type(exc).__name__}",
                    "seconds": round(time.monotonic() - started, 2)}

    @staticmethod
    def _probe_script(module_name: str, class_name: str) -> str:
        return textwrap.dedent(f'''\
            import json
            import sys
            try:
                from agents.{module_name}_agent import {class_name}
                agent = {class_name}()
                agent.start()
                assert getattr(agent, "_started", False), "agent did not start"
                assert getattr(agent, "capabilities", []), "agent has no declared capabilities"
                result = agent.execute("definitely.not.a.task", {{}})
                assert isinstance(result, dict) and result.get("status") == "error", "unknown task did not fail closed"
                agent.stop()
                print(json.dumps({{"probe": "ok"}}))
            except Exception as exc:
                print(json.dumps({{"probe": "fail", "error": type(exc).__name__}}))
                sys.exit(1)
        ''').strip()

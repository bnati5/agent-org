"""Model evaluation engine.

Runs candidate models through role-specific golden suites, scores them with deterministic hard
checks plus positional-consistency pairwise judging, and emits a quality-weighted ranking and
routing proposals. Read-only and internal: it performs no external writes. Stub-safe, so the full
machinery is exercised offline; real quality signal arrives when model_mode is litellm.

See docs/phase2x-measured-models-and-collaboration.md.
"""

from __future__ import annotations

import re
import time

from org_control.config import Settings
from org_control.llm import LLMClient
from org_control.model_eval_suites import (
    EVAL_SUITES,
    JUDGE_VALIDATION_SET,
    EvalTask,
    available_roles,
    run_checks,
    task_response_format,
)


JUDGE_SYSTEM = (
    "You are an impartial evaluator. You receive a task and two candidate answers labeled A and B. "
    "Reply with exactly one character, A or B, naming the better answer. No other text. /no_think"
)
# Quality is weighted above head-to-head wins so a model that is reliably correct on the hard
# checks is not beaten by one that merely argues better. Latency is a tiebreak only: the user
# wants quality, not speed.
WIN_WEIGHT = 0.55
CHECK_WEIGHT = 0.45
_JUDGE_CHOICE = re.compile(r"\b([AB])\b")


class ModelEvalError(RuntimeError):
    pass


class ModelEvalRunner:
    def __init__(self, settings: Settings, llm: LLMClient):
        self.settings = settings
        self.llm = llm

    def run(
        self,
        *,
        roles: list[str],
        candidates: list[str],
        judge_model: str | None,
        samples_per_task: int,
        validate_judge: bool = False,
    ) -> dict:
        selected_roles = self._resolve_roles(roles)
        selected_candidates = self._resolve_candidates(candidates)
        judge = (judge_model or self.settings.eval_judge_model).strip()
        samples = max(1, min(samples_per_task, 3))

        judge_agreement: float | None = None
        if validate_judge:
            validation = self.validate_judge(judge)
            judge_agreement = validation["agreement"] if validation else None

        role_results: list[dict] = []
        proposals: list[dict] = []
        for role in selected_roles:
            role_result = self._eval_role(role, selected_candidates, judge, samples)
            role_results.append(role_result)
            proposal = self._routing_proposal(role, role_result, selected_candidates)
            if proposal is not None:
                proposals.append(proposal)

        return {
            "mode": self.settings.model_mode,
            "judge_model": judge,
            "judge_agreement": judge_agreement,
            "candidates": selected_candidates,
            "roles": role_results,
            "proposed_routing": proposals,
            "judge_caveat": self._judge_caveat(judge_agreement, validate_judge),
            "truncated": False,
        }

    def validate_judge(self, judge: str) -> dict | None:
        """Measure how often the judge picks the clearly stronger answer on a clear-cut golden set.

        Low agreement means the judge model is unreliable and its rankings should be distrusted.
        Returns None in stub mode, where the judge cannot discriminate.
        """
        if self.settings.model_mode == "stub":
            return None
        correct = 0
        for pair in JUDGE_VALIDATION_SET:
            task = EvalTask(task_id="judge-validation", system="", prompt=pair.prompt, checks=())
            if self._compare(task, pair.strong, pair.weak, judge) == "x":
                correct += 1
        total = len(JUDGE_VALIDATION_SET)
        return {"agreement": round(correct / total, 4), "samples": total} if total else None

    def _judge_caveat(self, agreement: float | None, requested: bool) -> str:
        if agreement is None:
            if requested:
                return "Judge validation was requested but could not run (stub mode); rankings are provisional."
            return (
                "Judge not validated this run; rankings are provisional. "
                "Pass validate_judge to measure agreement against the golden set."
            )
        if agreement >= 0.8:
            return f"Judge agreed with {agreement:.0%} of the clear-cut golden set; rankings are trustworthy."
        return (
            f"Judge agreed with only {agreement:.0%} of the clear-cut golden set; "
            "treat rankings as unreliable and prefer the hard-check signal."
        )

    def _resolve_roles(self, roles: list[str]) -> list[str]:
        known = available_roles()
        if not roles:
            return known
        selected = [role for role in roles if role in EVAL_SUITES]
        if not selected:
            raise ModelEvalError("no known evaluation roles requested")
        return selected

    def _resolve_candidates(self, candidates: list[str]) -> list[str]:
        raw = candidates or [
            item.strip() for item in self.settings.eval_candidate_models.split(",") if item.strip()
        ]
        seen: set[str] = set()
        ordered: list[str] = []
        for model in raw:
            model = model.strip()
            if model and model not in seen:
                seen.add(model)
                ordered.append(model)
        if not ordered:
            raise ModelEvalError("model evaluation requires at least one candidate model")
        return ordered

    def _eval_role(self, role: str, candidates: list[str], judge: str, samples: int) -> dict:
        tasks = EVAL_SUITES[role]
        outputs: dict[tuple[str, str], str] = {}
        task_results: list[dict] = []
        check_rates: dict[str, list[float]] = {model: [] for model in candidates}
        latencies: dict[str, list[int]] = {model: [] for model in candidates}

        for model in candidates:
            for task in tasks:
                output, latency_ms, error = self._run_task(model, task, samples)
                outputs[(model, task.task_id)] = output
                outcomes = run_checks(task, output) if not error else []
                passed = sum(1 for outcome in outcomes if outcome.passed)
                rate = (passed / len(outcomes)) if outcomes else 0.0
                check_rates[model].append(rate)
                latencies[model].append(latency_ms)
                task_results.append(
                    {
                        "task_id": task.task_id,
                        "model": model,
                        "latency_ms": latency_ms,
                        "output_chars": len(output),
                        "check_pass_rate": round(rate, 4),
                        "checks": [
                            {"name": outcome.name, "passed": outcome.passed, "detail": outcome.detail[:240]}
                            for outcome in outcomes
                        ],
                        "error": error[:400],
                    }
                )

        wins, comparisons = self._pairwise(tasks, candidates, outputs, judge)
        rankings = self._rank(candidates, wins, comparisons, check_rates, latencies)
        return {
            "role": role,
            "candidates": candidates,
            "rankings": rankings,
            "task_results": task_results,
            "comparisons": comparisons,
        }

    def _run_task(self, model: str, task: EvalTask, samples: int) -> tuple[str, int, str]:
        best_output = ""
        total_ms = 0
        last_error = ""
        for _ in range(samples):
            start = time.perf_counter()
            try:
                result = self.llm.complete(
                    system=task.system,
                    prompt=task.prompt,
                    model=model,
                    response_format=task_response_format(task),
                )
                elapsed = int((time.perf_counter() - start) * 1000)
                total_ms += elapsed
                if not best_output:
                    best_output = result.content or ""
            except Exception as error:  # noqa: BLE001 - one failing model must not abort the suite
                last_error = str(error)
                total_ms += int((time.perf_counter() - start) * 1000)
        avg_ms = total_ms // max(1, samples)
        return best_output, avg_ms, last_error

    def _pairwise(
        self,
        tasks: tuple[EvalTask, ...],
        candidates: list[str],
        outputs: dict[tuple[str, str], str],
        judge: str,
    ) -> tuple[dict[str, float], int]:
        wins: dict[str, float] = {model: 0.0 for model in candidates}
        comparisons = 0
        for task in tasks:
            for i in range(len(candidates)):
                for j in range(i + 1, len(candidates)):
                    left, right = candidates[i], candidates[j]
                    verdict = self._compare(task, outputs[(left, task.task_id)], outputs[(right, task.task_id)], judge)
                    comparisons += 1
                    if verdict == "x":
                        wins[left] += 1.0
                    elif verdict == "y":
                        wins[right] += 1.0
                    else:
                        wins[left] += 0.5
                        wins[right] += 0.5
        return wins, comparisons

    def _compare(self, task: EvalTask, out_x: str, out_y: str, judge: str) -> str:
        """Positional-consistency judging: a candidate wins only if it is preferred in both orders."""
        if self.settings.model_mode == "stub":
            return "tie"
        first = self._judge_once(task, out_x, out_y, judge)
        second = self._judge_once(task, out_y, out_x, judge)
        if first == "A" and second == "B":
            return "x"
        if first == "B" and second == "A":
            return "y"
        return "tie"

    def _judge_once(self, task: EvalTask, answer_a: str, answer_b: str, judge: str) -> str | None:
        prompt = (
            f"Task:\n{task.prompt}\n\n"
            f"Answer A:\n{answer_a[:4000]}\n\n"
            f"Answer B:\n{answer_b[:4000]}\n\n"
            "Which answer is better for the task? Reply A or B only."
        )
        try:
            result = self.llm.complete(system=JUDGE_SYSTEM, prompt=prompt, model=judge)
        except Exception:  # noqa: BLE001 - an unavailable judge degrades to a tie, never aborts
            return None
        match = _JUDGE_CHOICE.search((result.content or "").upper())
        return match.group(1) if match else None

    def _rank(
        self,
        candidates: list[str],
        wins: dict[str, float],
        comparisons: int,
        check_rates: dict[str, list[float]],
        latencies: dict[str, list[int]],
    ) -> list[dict]:
        per_model_comparisons = max(0, comparisons // max(1, len(candidates) - 1)) if len(candidates) > 1 else 0
        scored: list[dict] = []
        for model in candidates:
            check_rate = sum(check_rates[model]) / len(check_rates[model]) if check_rates[model] else 0.0
            avg_latency = sum(latencies[model]) // len(latencies[model]) if latencies[model] else 0
            if per_model_comparisons > 0:
                win_rate = wins[model] / per_model_comparisons
            else:
                win_rate = check_rate
            win_rate = max(0.0, min(1.0, win_rate))
            score = max(0.0, min(1.0, WIN_WEIGHT * win_rate + CHECK_WEIGHT * check_rate))
            scored.append(
                {
                    "model": model,
                    "win_rate": round(win_rate, 4),
                    "check_pass_rate": round(check_rate, 4),
                    "avg_latency_ms": avg_latency,
                    "score": round(score, 4),
                }
            )
        scored.sort(key=lambda entry: (-entry["score"], -entry["check_pass_rate"], entry["avg_latency_ms"], entry["model"]))
        for rank, entry in enumerate(scored, start=1):
            entry["rank"] = rank
        return scored

    def _routing_proposal(self, role: str, role_result: dict, candidates: list[str]) -> dict | None:
        """Propose a routing change only when the incumbent was tested and strictly beaten.

        If the configured model for a role was not among the candidates, we have no basis to
        recommend changing it, so we stay silent. A tie never triggers a change.
        """
        if role == "research_sensitive":
            return None
        rankings = role_result["rankings"]
        if not rankings:
            return None
        current = self._current_model_for_role(role)
        if current not in candidates:
            return None
        current_entry = next((entry for entry in rankings if entry["model"] == current), None)
        top = rankings[0]
        if current_entry is None or top["model"] == current:
            return None
        if top["score"] <= current_entry["score"] + 1e-9 or top["check_pass_rate"] <= 0.0:
            return None
        return {
            "role": role,
            "current_model": current,
            "recommended_model": top["model"],
            "win_rate": top["win_rate"],
            "check_pass_rate": top["check_pass_rate"],
            "rationale": (
                f"{top['model']} beat configured {current} for {role} "
                f"(score {top['score']:.2f} vs {current_entry['score']:.2f}, "
                f"checks {top['check_pass_rate']:.2f} vs {current_entry['check_pass_rate']:.2f}). "
                "Propose as a reviewed routing change."
            ),
        }

    def _current_model_for_role(self, role: str) -> str:
        mapping = {
            "research": self.settings.default_model,
            "planning": self.settings.reason_model,
            "synthesis": self.settings.reason_model,
            "json_scoring": self.settings.reason_model,
            "code": self.settings.code_model,
        }
        return mapping.get(role, self.settings.default_model)

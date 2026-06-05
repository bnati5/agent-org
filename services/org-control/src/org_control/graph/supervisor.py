from __future__ import annotations

from datetime import UTC, datetime

from langgraph.graph import END, START, StateGraph

from org_control.audit import AuditLogger, summarize_message
from org_control.config import Settings
from org_control.graph.agents import build_workers
from org_control.graph.state import SupervisorState
from org_control.handoffs import HandoffRegistry
from org_control.llm import LLMClient
from org_control.model_routing import select_manager_model, select_worker_model
from org_control.models import AgentMessageRequest, AuditRecord, OrgResponse, PolicyDecision, WorkerResult
from org_control.policies import evaluate_message


class SupervisorRunner:
    def __init__(self, settings: Settings, audit: AuditLogger, llm: LLMClient, handoffs: HandoffRegistry):
        self.settings = settings
        self.audit = audit
        self.llm = llm
        self.handoffs = handoffs
        self.workers = build_workers(settings)
        self.app = self._build_graph()

    def run(self, *, request_id: str, message: str, department: str, memory_context: str = "") -> OrgResponse:
        initial: SupervisorState = {
            "request_id": request_id,
            "message": message,
            "memory_context": memory_context,
            "department": department,
            "route": "supervisor",
            "visited_workers": [],
            "workers": [],
            "handoffs": [],
            "policy_decisions": [],
            "final_response": "",
        }
        result = self.app.invoke(initial)
        return OrgResponse(
            request_id=request_id,
            final_response=result["final_response"],
            manager="executive_manager",
            workers=result["workers"],
            policy_decisions=result["policy_decisions"],
            handoffs=result["handoffs"],
        )

    def _build_graph(self):
        graph = StateGraph(SupervisorState)
        graph.add_node("supervisor", self._supervisor)
        graph.add_node("research_worker", self._run_research_worker)
        graph.add_node("planning_worker", self._run_planning_worker)
        graph.add_edge(START, "supervisor")
        graph.add_conditional_edges(
            "supervisor",
            lambda state: state["route"],
            {
                "research_worker": "research_worker",
                "planning_worker": "planning_worker",
                "final": END,
            },
        )
        graph.add_edge("research_worker", "supervisor")
        graph.add_edge("planning_worker", "supervisor")
        return graph.compile()

    def _supervisor(self, state: SupervisorState) -> SupervisorState:
        lower = state["message"].lower()
        needs_research = "research" in lower or "fact" in lower or "current" in lower
        needs_planning = "plan" in lower or "step" in lower or "implement" in lower
        if not needs_research and not needs_planning:
            needs_research = True
            needs_planning = True

        visited = set(state["visited_workers"])
        if needs_research and "research_worker" not in visited:
            state["route"] = "research_worker"
            self._record_handoff_pair(state, "research_worker")
            return state
        if needs_planning and "planning_worker" not in visited:
            state["route"] = "planning_worker"
            self._record_handoff_pair(state, "planning_worker")
            return state

        manager_result = self.llm.complete(
            system="You are the executive manager. Combine worker outputs into a concise response.",
            prompt=self._manager_prompt(state),
            model=select_manager_model(self.settings, message=state["message"], worker_count=len(state["workers"])),
        )
        state["final_response"] = manager_result.content
        state["route"] = "final"
        return state

    def _run_research_worker(self, state: SupervisorState) -> SupervisorState:
        return self._run_worker(state, "research_worker")

    def _run_planning_worker(self, state: SupervisorState) -> SupervisorState:
        return self._run_worker(state, "planning_worker")

    def _run_worker(self, state: SupervisorState, worker_name: str) -> SupervisorState:
        worker = self.workers[worker_name]
        result = worker.run(
            state["message"],
            self.llm,
            memory_context=state["memory_context"],
            model=select_worker_model(self.settings, worker_name=worker_name, message=state["message"]),
        )
        state["workers"].append(result)
        state["visited_workers"].append(worker_name)
        decision = evaluate_message(
            AgentMessageRequest(
                from_agent=worker_name,
                to_agent="same_department_manager",
                department=state["department"],
                message=result.content,
            )
        )
        state["policy_decisions"].append(decision)
        self._write_audit(
            state=state,
            event_type="worker_return",
            from_agent=worker_name,
            to_agent="same_department_manager",
            decision=decision,
            message=result.content,
            model_used=result.model_used,
        )
        return state

    def _record_handoff_pair(self, state: SupervisorState, worker_name: str) -> None:
        executive_decision = evaluate_message(
            AgentMessageRequest(
                from_agent="executive_manager",
                to_agent="department_manager",
                department=state["department"],
                message=f"Route request to department for {worker_name}",
            )
        )
        worker_decision = evaluate_message(
            AgentMessageRequest(
                from_agent="department_manager",
                to_agent=worker_name,
                department=state["department"],
                message=f"Delegate request to {worker_name}",
            )
        )
        state["policy_decisions"].extend([executive_decision, worker_decision])
        executive_handoff = self.handoffs.issue(
            request_id=state["request_id"],
            from_agent="executive_manager",
            to_agent="department_manager",
            department=state["department"],
        )
        worker_handoff = self.handoffs.issue(
            request_id=state["request_id"],
            from_agent="department_manager",
            to_agent=worker_name,
            department=state["department"],
        )
        state["handoffs"].extend([executive_handoff, worker_handoff])
        self._write_audit(
            state=state,
            event_type="manager_handoff",
            from_agent="executive_manager",
            to_agent="department_manager",
            decision=executive_decision,
            message=f"Route request to department for {worker_name}",
            metadata={"handoff_id": executive_handoff.handoff_id},
        )
        self._write_audit(
            state=state,
            event_type="worker_handoff",
            from_agent="department_manager",
            to_agent=worker_name,
            decision=worker_decision,
            message=f"Delegate request to {worker_name}",
            metadata={"handoff_id": worker_handoff.handoff_id},
        )

    def _write_audit(
        self,
        *,
        state: SupervisorState,
        event_type: str,
        from_agent: str,
        to_agent: str,
        decision: PolicyDecision,
        message: str,
        model_used: str | None = None,
        metadata: dict[str, str] | None = None,
    ) -> None:
        self.audit.write(
            AuditRecord(
                request_id=state["request_id"],
                timestamp=datetime.now(UTC),
                event_type=event_type,
                from_agent=from_agent,
                to_agent=to_agent,
                department=state["department"],
                allowed=decision.allowed,
                reason=decision.reason,
                message_summary=summarize_message(message),
                model_used=model_used,
                trace_id=None,
                metadata=metadata or {},
            )
        )

    def _manager_prompt(self, state: SupervisorState) -> str:
        worker_text = "\n".join(f"{worker.agent}: {worker.content}" for worker in state["workers"])
        memory_context = state["memory_context"]
        prefix = f"{memory_context}\n\n" if memory_context else ""
        return f"{prefix}User request: {state['message']}\nWorker outputs:\n{worker_text}"

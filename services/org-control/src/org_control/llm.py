from __future__ import annotations

from dataclasses import dataclass

from org_control.config import Settings


@dataclass(frozen=True)
class LLMResult:
    content: str
    model_used: str


class LLMClient:
    def __init__(self, settings: Settings):
        self.settings = settings

    def complete(
        self,
        *,
        system: str,
        prompt: str,
        model: str | None = None,
        response_format: dict | None = None,
    ) -> LLMResult:
        selected_model = model or self.settings.default_model
        if self.settings.model_mode == "stub":
            return self._stub_complete(system=system, prompt=prompt, model=selected_model)
        return self._litellm_complete(
            system=system,
            prompt=prompt,
            model=selected_model,
            response_format=response_format,
        )

    def _stub_complete(self, *, system: str, prompt: str, model: str) -> LLMResult:
        normalized_system = system.lower()
        if "research" in normalized_system:
            content = f"Research summary: identified relevant constraints for '{prompt[:80]}'."
        elif "planning" in normalized_system:
            content = f"Planning summary: proposed ordered next steps for '{prompt[:80]}'."
        else:
            content = f"Manager summary: coordinated Phase 0 response for '{prompt[:80]}'."
        return LLMResult(content=content, model_used=f"stub/{model}")

    def _litellm_complete(
        self,
        *,
        system: str,
        prompt: str,
        model: str,
        response_format: dict | None = None,
    ) -> LLMResult:
        from openai import OpenAI

        client = OpenAI(api_key=self.settings.litellm_api_key, base_url=self.settings.litellm_base_url)
        extra: dict = {}
        if response_format is not None:
            extra["response_format"] = response_format
        response = client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": system},
                {"role": "user", "content": prompt},
            ],
            **extra,
        )
        content = response.choices[0].message.content or ""
        return LLMResult(content=content, model_used=model)

from abc import ABC, abstractmethod

from pydantic import BaseModel


class LLMRequest(BaseModel):
    prompt: str
    system_prompt: str | None = None


class LLMResponse(BaseModel):
    text: str | None
    latency_ms: float
    error: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0

    @property
    def ok(self) -> bool:
        return self.error is None


class LLMClient(ABC):
    @abstractmethod
    def complete(self, request: LLMRequest) -> LLMResponse:
        """Send one request to the model and return a normalized response"""

from abc import ABC, abstractmethod
from typing import Literal

from pydantic import BaseModel, Field


class ImageInput(BaseModel):
    data: bytes
    media_type: Literal["image/jpeg", "image/png", "image/gif", "image/webp"]


class LLMRequest(BaseModel):
    prompt: str
    system_prompt: str | None = None
    # The class (not an instance) the output must follow. None = free text.
    output_schema: type[BaseModel] | None = None
    images: list[ImageInput] = Field(default_factory=list)


class LLMResponse(BaseModel):
    text: str | None
    latency_ms: float
    error: str | None = None  # layer 1: API call failed
    input_tokens: int = 0
    output_tokens: int = 0
    parsed: BaseModel | None = None  # layer 2: instance of output_schema
    parse_error: str | None = None  # layer 2: call ok, content invalid

    @property
    def ok(self) -> bool:
        return self.error is None


class LLMClient(ABC):
    @abstractmethod
    def complete(self, request: LLMRequest) -> LLMResponse:
        """Send one request to the model and return a normalized response"""

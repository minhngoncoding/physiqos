from abc import ABC, abstractmethod

from evals.llm.base import LLMResponse


class Predictor(ABC):
    @abstractmethod
    def predict(self, sample: dict) -> LLMResponse:
        """Run the model on one dataset example"""

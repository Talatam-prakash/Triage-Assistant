from app.providers.llm_client import LLMClient, LLMCallResult
from app.providers.fake_llm import FakeLLMProvider, LLMError, LLMResponse
import json

class TriageAssistant:
    def __init__(self):
        self.llm_client = LLMClient(provider=FakeLLMProvider, max_retry=3, seed=42)

    def _run(self,prompt, casenote):

        response = self.llm_client.invoke(prompt ,casenote)

        





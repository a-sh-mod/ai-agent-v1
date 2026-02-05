from dotenv import load_dotenv
load_dotenv()

from langchain_openai import ChatOpenAI
from langchain_core.messages import SystemMessage, HumanMessage
from openai import RateLimitError, APIConnectionError, APIStatusError
import time

SYSTEM_PROMPT = (
    "You are Aryan's productivity assistant. Be direct and action-oriented. "
    "Keep answers short. If asked to plan the day, propose a simple schedule and next 3 actions."
)

class AIAgent:
    def __init__(self, model: str = "gpt-4.1-nano"):
        self.llm = ChatOpenAI(model=model, temperature=0.2)

    def respond(self, user_input: str) -> str:
        messages = [
            SystemMessage(content=SYSTEM_PROMPT),
            HumanMessage(content=user_input),
        ]

        for attempt in range(3):
            try:
                resp = self.llm.invoke(messages)
                text = (resp.content or "").strip()
                return text if text else "I didn’t get a response back. Try again."
            except RateLimitError:
                return "OpenAI quota/billing issue (429). Check Billing/Usage, then try again."
            except (APIConnectionError, APIStatusError):
                if attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                return "Network/server issue talking to the model. Try again in a minute."
            except Exception as e:
                return f"Unexpected error: {e}"

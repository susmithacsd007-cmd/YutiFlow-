"""Request a structured suggestion from the configured Lyzr agent."""

import json
import os
import re
from urllib.error import URLError
from urllib.request import Request, urlopen
from uuid import uuid4


LYZR_URL = "https://agent-prod.studio.lyzr.ai/v3/inference/chat/"


def extract(prompt, response_model, *, timeout=7):
    key = os.getenv("LYZR_API_KEY")
    agent = os.getenv("LYZR_INVENTORY_AGENT_ID") or os.getenv("LYZR_AGENT_ID")
    user = os.getenv("LYZR_USER_ID")
    if not (key and agent and user):
        return None
    request = Request(
        LYZR_URL,
        data=json.dumps({"agent_id": agent, "user_id": user, "session_id": str(uuid4()),
                         "message": json.dumps(prompt, ensure_ascii=False)}).encode(),
        headers={"Content-Type": "application/json", "x-api-key": key}, method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            raw = response.read(32769)
        if len(raw) <= 32768:
            answer = json.loads(raw)["response"]
            answer = re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", answer).strip()
            return response_model.model_validate_json(answer)
    except (URLError, TimeoutError, ConnectionError, ValueError, KeyError, TypeError, AttributeError):
        return None

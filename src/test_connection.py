"""Smallest possible test: confirms your API key + package setup actually work
before we build anything more complex on top of it.

Usage:
    python3 src/test_connection.py
"""

import os
from dotenv import load_dotenv
from langchain_groq import ChatGroq

load_dotenv()

api_key = os.environ.get("GROQ_API_KEY")
if not api_key:
    raise SystemExit(
        "GROQ_API_KEY not found. Did you copy .env.example to .env and add your key?"
    )

MODEL_NAME = "openai/gpt-oss-120b"  # same model used in graph.py

llm = ChatGroq(model=MODEL_NAME, api_key=api_key)

response = llm.invoke("In one sentence, what does a logistics coordinator do?")

print("Connection successful. Model responded:\n")
print(response.text())

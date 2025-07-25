from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import List, Dict
from fastapi.middleware.cors import CORSMiddleware
import json
import os

from llm_adapters.openai_adapter import OpenAIAdapter
from llm_adapters.minmax_adapter import MinimaxAdapter
from llm_adapters.wenxin_adapter import WenxinAdapter

# --- Constants ---
PROVIDERS_JSON_PATH = "providers.json"
ROLE_ASSIGNMENTS_JSON_PATH = "role_assignments.json"

app = FastAPI()

# --- CORS Middleware ---
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins
    allow_credentials=True,
    allow_methods=["*"],  # Allows all methods
    allow_headers=["*"],  # Allows all headers
)

# --- Pydantic Models ---
class Message(BaseModel):
    role: str
    content: str

class LLMProvider(BaseModel):
    id: int
    provider: str
    modelName: str
    apiUrl: str
    apiKey: str
    status: str

class ChatCompletionRequest(BaseModel):
    provider: str
    api_url: str
    api_key: str
    model_name: str
    messages: List[Message]

# --- Adapter Factory ---
def get_adapter(provider: str):
    if provider in ["deepseek", "doubao", "kimi", "qwen"]:
        return OpenAIAdapter()
    elif provider == "minmax":
        return MinimaxAdapter()
    elif provider == "wenxin":
        return WenxinAdapter()
    else:
        raise HTTPException(status_code=400, detail=f"Provider '{provider}' is not supported.")

# --- API Endpoints ---
@app.get("/")
def read_root():
    return {"Hello": "World"}

@app.post("/api/v1/chat/completions")
async def chat_completions(request: ChatCompletionRequest):
    adapter = get_adapter(request.provider)
    try:
        response = await adapter.chat_completion(request)
        return response
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

@app.get("/api/v1/providers", response_model=List[LLMProvider])
def get_providers():
    if not os.path.exists(PROVIDERS_JSON_PATH):
        return []
    with open(PROVIDERS_JSON_PATH, 'r', encoding='utf-8') as f:
        return json.load(f)

@app.post("/api/v1/providers")
def save_providers(providers: List[LLMProvider]):
    with open(PROVIDERS_JSON_PATH, 'w', encoding='utf-8') as f:
        json.dump([p.dict() for p in providers], f, ensure_ascii=False, indent=4)
    return {"message": "Providers saved successfully."}

@app.get("/api/v1/roles/assignments", response_model=Dict[str, str])
def get_role_assignments():
    if not os.path.exists(ROLE_ASSIGNMENTS_JSON_PATH):
        return {}
    with open(ROLE_ASSIGNMENTS_JSON_PATH, 'r', encoding='utf-8') as f:
        return json.load(f)

@app.post("/api/v1/roles/assignments")
def save_role_assignments(assignments: Dict[str, str]):
    with open(ROLE_ASSIGNMENTS_JSON_PATH, 'w', encoding='utf-8') as f:
        json.dump(assignments, f, ensure_ascii=False, indent=4)
    return {"message": "Role assignments saved successfully."}
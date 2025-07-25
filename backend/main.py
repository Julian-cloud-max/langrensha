from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import List
from fastapi.middleware.cors import CORSMiddleware

from llm_adapters.openai_adapter import OpenAIAdapter
from llm_adapters.minmax_adapter import MinimaxAdapter
from llm_adapters.wenxin_adapter import WenxinAdapter

app = FastAPI()

# Set up CORS middleware
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allows all origins
    allow_credentials=True,
    allow_methods=["*"],  # Allows all methods
    allow_headers=["*"],  # Allows all headers
)

class Message(BaseModel):
    role: str
    content: str

class ChatCompletionRequest(BaseModel):
    provider: str
    api_url: str
    api_key: str
    model_name: str
    messages: List[Message]

def get_adapter(provider: str):
    if provider in ["deepseek", "doubao", "kimi", "qwen"]:
        return OpenAIAdapter()
    elif provider == "minmax":
        return MinimaxAdapter()
    elif provider == "wenxin":
        return WenxinAdapter()
    else:
        raise HTTPException(status_code=400, detail=f"Provider '{provider}' is not supported.")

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

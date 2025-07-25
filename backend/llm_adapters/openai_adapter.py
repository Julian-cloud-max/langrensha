import aiohttp
from .base_adapter import BaseAdapter

class OpenAIAdapter(BaseAdapter):
    async def chat_completion(self, request):
        headers = {
            "Authorization": f"Bearer {request.api_key}",
            "Content-Type": "application/json"
        }
        
        data = {
            "model": request.model_name,
            "messages": [msg.dict() for msg in request.messages]
        }
        
        async with aiohttp.ClientSession() as session:
            async with session.post(request.api_url, headers=headers, json=data) as response:
                return await response.json()

from abc import ABC, abstractmethod

class BaseAdapter(ABC):
    @abstractmethod
    async def chat_completion(self, request):
        pass

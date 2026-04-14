import os
from openai import OpenAI
from django.conf import settings

def get_ai_client():
    """
    Returns an OpenAI-compatible client based on the current AI_MODE.
    """
    mode = getattr(settings, "AI_MODE", "online").lower()
    
    if mode == "offline":
        base_url = getattr(settings, "OLLAMA_BASE_URL", "http://localhost:11434/v1")
        print(f"[AI Bridge] Using OFFLINE mode (Ollama at {base_url})")
        return OpenAI(
            base_url=base_url,
            api_key="ollama", # Ollama doesn't require a real key
        )
    
    # Default to Online (OpenAI)
    api_key = getattr(settings, "OPENAI_API_KEY", None)
    if not api_key:
        print("[AI Bridge] WARNING: OPENAI_API_KEY not found in settings. Trying environment...")
    return OpenAI(api_key=api_key)

def get_model_name(default_online_model="gpt-4o"):
    """
    Returns the model name to use based on the current AI_MODE.
    """
    mode = getattr(settings, "AI_MODE", "online").lower()
    
    if mode == "offline":
        return getattr(settings, "OFFLINE_MODEL", "qwen2.5:14b")
    
    return default_online_model

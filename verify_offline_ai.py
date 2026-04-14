import os
import sys
import django

# Setup Django environment to access settings
sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'fintag_project.settings')
django.setup()

from django.conf import settings
from converter_extracter.ensemble.ai_client import get_ai_client, get_model_name

def test_connectivity():
    print("--- FIntag AI Connection Diagnostic ---")
    mode = getattr(settings, "AI_MODE", "online")
    model = get_model_name()
    print(f"Current MODE: {mode}")
    print(f"Target MODEL: {model}")
    
    client = get_ai_client()
    
    print("\nPinging AI service...")
    try:
        # Simple test prompt
        response = client.chat.completions.create(
            model=model,
            messages=[{"role": "user", "content": "Say 'Connection Successful' in one word."}],
            max_tokens=10
        )
        answer = response.choices[0].message.content.strip()
        print(f"AI Response: {answer}")
        print("\nSUCCESS: The AI pipeline is connected and working!")
    except Exception as e:
        print("\nFAILED: Could not connect to the AI service.")
        print(f"Error Details: {e}")
        
        if mode == "offline":
            print("\nTroubleshooting for Offline Mode:")
            print("1. Is Ollama running?")
            print(f"2. Have you run 'ollama run {model}' to download the model?")
            print(f"3. Is the endpoint {getattr(settings, 'OLLAMA_BASE_URL', '')} correct?")
        else:
            print("\nTroubleshooting for Online Mode:")
            print("1. Check your internet connection.")
            print("2. Verify your OPENAI_API_KEY in settings.py.")

if __name__ == "__main__":
    test_connectivity()

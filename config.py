import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    # Gemini Configuration
    GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "AIzaSyCZcvnDssDL0omVzwdVtco7TzdCzaj_8Jw")
    GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-pro")
    GEMINI_TEMPERATURE = float(os.getenv("GEMINI_TEMPERATURE", "0.3"))
    
    # MCP Configuration  
    MCP_SERVER_URL = os.getenv("MCP_SERVER_URL", "http://localhost:3333")
    MCP_TIMEOUT = int(os.getenv("MCP_TIMEOUT", "30"))
    
    # Logging
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    
    @classmethod
    def validate(cls):
        """Validate configuration"""
        if not cls.GEMINI_API_KEY:
            raise ValueError("GEMINI_API_KEY is required")
        if not cls.GEMINI_API_KEY.startswith("AIza"):
            raise ValueError("Invalid Gemini API key format")
        return True
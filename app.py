# app.py - Fixed Flask App with corrected MCP Client
from flask import Flask, request, jsonify, send_file
from flask_cors import CORS
import asyncio
import logging
import os
import time
import sys
import json
import aiohttp
from typing import Dict, List, Any, Optional
import google.generativeai as genai
from dataclasses import dataclass, field
import traceback

# --- Logging Configuration ---
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(name)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('app.log', mode='a', encoding='utf-8')
    ]
)
logger = logging.getLogger(__name__)

@dataclass
class MCPConfig:
    server_url: str = "http://localhost:3333"
    timeout: int = 60
    max_retries: int = 3

@dataclass
class GeminiConfig:
    api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    model: str = "gemini-1.5-flash"
    temperature: float = 0.1
    max_tokens: int = 2000

    def __post_init__(self):
        if not self.api_key:
            raise ValueError("GEMINI_API_KEY environment variable is required")

class MCPClient:
    """Fixed MCP Client with proper Accept headers"""
    
    def __init__(self, config: MCPConfig):
        self.config = config
        self.session = None
        self.connector = None
        self.session_id = None

    async def __aenter__(self):
        # Create HTTP connector with proper settings
        self.connector = aiohttp.TCPConnector(
            limit=10,
            limit_per_host=5,
            keepalive_timeout=30,
            enable_cleanup_closed=True
        )

        # FIXED: Correct Accept headers for MCP protocol
        headers = {
            'Accept': 'application/json, text/event-stream',  # Both content types required
            'Content-Type': 'application/json',
            'User-Agent': 'MCP-Flask-Client/1.0'
        }

        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=self.config.timeout),
            connector=self.connector,
            headers=headers
        )

        # Initialize MCP session
        await self._initialize_mcp_session()
        
        logger.info("✅ MCP Client session created successfully")
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.session:
            await self.session.close()
        if self.connector:
            await self.connector.close()

    async def _initialize_mcp_session(self):
        """Initialize MCP session with proper error handling"""
        try:
            # MCP initialize payload
            init_payload = {
                "jsonrpc": "2.0",
                "method": "initialize",
                "params": {
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "clientInfo": {"name": "flask-automation", "version": "1.0.0"}
                },
                "id": 1
            }

            mcp_endpoint = f"{self.config.server_url}/mcp"
            
            logger.info("🔗 Initializing MCP session...")
            logger.debug(f"📤 Sending to: {mcp_endpoint}")
            logger.debug(f"📤 Payload: {json.dumps(init_payload, indent=2)}")
            
            # Send initialization request WITHOUT session ID header (first time)
            async with self.session.post(mcp_endpoint, json=init_payload) as response:
                logger.info(f"📊 Initialize response status: {response.status}")
                logger.debug(f"📊 Response headers: {dict(response.headers)}")
                
                if response.status == 200:
                    content_type = response.headers.get('content-type', '').lower()
                    logger.debug(f"📊 Content-Type: {content_type}")
                    
                    # Handle different response types
                    if 'text/event-stream' in content_type:
                        # Server-Sent Events response
                        response_text = await response.text()
                        logger.debug(f"📥 SSE Response: {response_text}")
                        
                        # Extract session ID from SSE
                        lines = response_text.strip().split('\n')
                        for line in lines:
                            line = line.strip()
                            # Look for session ID in headers
                            if line.startswith('session-id:'):
                                self.session_id = line.split('session-id:')[1].strip()
                                logger.info(f"✅ Session ID from SSE header: {self.session_id}")
                                return
                            # Look for session ID in data
                            elif line.startswith('data: {'):
                                try:
                                    json_str = line[6:]  # Remove 'data: ' prefix
                                    data = json.loads(json_str)
                                    if 'sessionId' in data:
                                        self.session_id = data['sessionId']
                                        logger.info(f"✅ Session ID from SSE data: {self.session_id}")
                                        return
                                    elif 'result' in data and isinstance(data['result'], dict):
                                        if 'sessionId' in data['result']:
                                            self.session_id = data['result']['sessionId']
                                            logger.info(f"✅ Session ID from SSE result: {self.session_id}")
                                            return
                                except json.JSONDecodeError:
                                    continue
                    
                    elif 'application/json' in content_type:
                        # JSON response
                        try:
                            data = await response.json()
                            logger.debug(f"📥 JSON Response: {json.dumps(data, indent=2)}")
                            
                            # Extract session ID from various locations
                            if 'sessionId' in data:
                                self.session_id = data['sessionId']
                            elif 'result' in data and isinstance(data['result'], dict):
                                if 'sessionId' in data['result']:
                                    self.session_id = data['result']['sessionId']
                            
                            if self.session_id:
                                logger.info(f"✅ Session ID from JSON: {self.session_id}")
                                return
                        except json.JSONDecodeError as e:
                            logger.warning(f"⚠️ Failed to parse JSON response: {e}")
                    
                    # Check response headers for session ID
                    session_id = response.headers.get('mcp-session-id')
                    if session_id:
                        self.session_id = session_id
                        logger.info(f"✅ Session ID from response header: {session_id}")
                        return
                    
                    # Generate fallback session ID if none provided
                    self.session_id = f"session-{int(time.time())}-{os.getpid()}"
                    logger.warning(f"⚠️ No session ID from server, using generated: {self.session_id}")
                    
                else:
                    error_text = await response.text()
                    logger.error(f"❌ MCP initialize failed: {response.status} - {error_text}")
                    raise ConnectionError(f"Failed to initialize MCP session: {response.status} - {error_text}")
                    
        except Exception as e:
            logger.error(f"❌ MCP session initialization failed: {e}")
            logger.error(f"❌ Traceback: {traceback.format_exc()}")
            raise

    async def execute_actions(self, actions: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Execute actions with proper session handling"""
        try:
            logger.info(f"🎬 Executing {len(actions)} actions via MCP")
            
            # Ensure we have a session ID
            if not self.session_id:
                logger.warning("⚠️ No session ID available, attempting to reinitialize...")
                await self._initialize_mcp_session()
            
            # Create the MCP tool call payload
            payload = {
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {
                    "name": "web_automation",
                    "arguments": {
                        "actions": actions
                    }
                },
                "id": int(time.time())
            }

            mcp_endpoint = f"{self.config.server_url}/mcp"
            
            # Add session ID to headers
            headers = {}
            if self.session_id:
                headers['mcp-session-id'] = self.session_id
                logger.debug(f"📋 Using session ID: {self.session_id}")
            
            logger.debug(f"📤 Sending to {mcp_endpoint}")
            logger.debug(f"📤 Headers: {headers}")
            logger.debug(f"📤 Payload: {json.dumps(payload, indent=2)}")
            
            async with self.session.post(mcp_endpoint, json=payload, headers=headers) as response:
                logger.info(f"📊 Response status: {response.status}")
                
                if response.status == 200:
                    content_type = response.headers.get('content-type', '').lower()
                    
                    if 'text/event-stream' in content_type:
                        # Handle Server-Sent Events
                        response_text = await response.text()
                        logger.debug(f"📥 SSE Response: {response_text[:500]}...")
                        
                        return self._parse_sse_response(response_text)
                    else:
                        # Handle JSON response
                        result = await response.json()
                        logger.debug(f"📥 JSON Response: {json.dumps(result, indent=2)}")
                        
                        if 'result' in result:
                            return self._parse_mcp_result(result['result'])
                        elif 'error' in result:
                            error_info = result['error']
                            return {
                                "success": False,
                                "error": error_info.get('message', 'MCP error'),
                                "error_code": error_info.get('code', -1),
                                "details": str(error_info)
                            }
                        else:
                            return {
                                "success": False,
                                "message": "Unexpected response format",
                                "raw_response": result
                            }
                else:
                    # Handle HTTP errors
                    error_text = await response.text()
                    logger.error(f"❌ HTTP error {response.status}: {error_text}")
                    
                    return {
                        "success": False,
                        "error": f"HTTP {response.status}: {response.reason}",
                        "details": error_text[:200]
                    }

        except Exception as e:
            logger.error(f"❌ Action execution error: {e}")
            logger.error(f"❌ Traceback: {traceback.format_exc()}")
            return {
                "success": False,
                "error": "Action execution failed",
                "details": str(e)
            }

    def _parse_sse_response(self, response_text: str) -> Dict[str, Any]:
        """Parse Server-Sent Events response"""
        try:
            lines = response_text.strip().split('\n')
            
            for line in lines:
                line = line.strip()
                if line.startswith('data: {'):
                    try:
                        json_str = line[6:]  # Remove 'data: ' prefix
                        data = json.loads(json_str)
                        
                        if 'result' in data:
                            return self._parse_mcp_result(data['result'])
                        elif 'error' in data:
                            error_info = data['error']
                            return {
                                "success": False,
                                "error": error_info.get('message', 'SSE error'),
                                "error_code": error_info.get('code', -1)
                            }
                    except json.JSONDecodeError:
                        continue
            
            return {
                "success": False,
                "message": "No valid result in SSE response",
                "raw_response": response_text[:200]
            }
            
        except Exception as e:
            logger.error(f"❌ Error parsing SSE response: {e}")
            return {
                "success": False,
                "error": "Failed to parse SSE response",
                "details": str(e)
            }

    def _parse_mcp_result(self, mcp_result: Any) -> Dict[str, Any]:
        """Parse MCP result into standardized format"""
        try:
            if isinstance(mcp_result, dict):
                if 'content' in mcp_result and mcp_result['content']:
                    # MCP tool response format
                    content_items = mcp_result['content']
                    if isinstance(content_items, list) and len(content_items) > 0:
                        content = content_items[0]
                        if content.get('type') == 'text' and 'text' in content:
                            try:
                                # Try to parse as JSON
                                action_result = json.loads(content['text'])
                                return {
                                    "success": action_result.get('success', True),
                                    "message": action_result.get('message', 'Action completed'),
                                    "current_url": action_result.get('currentUrl', ''),
                                    "current_title": action_result.get('currentTitle', ''),
                                    "results": action_result.get('results', [])
                                }
                            except json.JSONDecodeError:
                                return {
                                    "success": True,
                                    "message": content['text'],
                                    "results": []
                                }
                else:
                    # Direct result format
                    return {
                        "success": mcp_result.get('success', True),
                        "message": mcp_result.get('message', 'Action completed'),
                        "current_url": mcp_result.get('currentUrl', ''),
                        "current_title": mcp_result.get('currentTitle', ''),
                        "results": mcp_result.get('results', [])
                    }
            
            return {
                "success": True,
                "message": f"Result: {str(mcp_result)}",
                "results": []
            }
            
        except Exception as e:
            logger.error(f"❌ Error parsing MCP result: {e}")
            return {
                "success": False,
                "error": "Failed to parse MCP result",
                "details": str(e)
            }

class PlaywrightMCPOrchestrator:
    """Orchestrator with updated MCP client"""
    
    def __init__(self, gemini_config: GeminiConfig = None, mcp_config: MCPConfig = None):
        self.gemini_config = gemini_config or GeminiConfig()
        self.mcp_config = mcp_config or MCPConfig()
        
        # Initialize Gemini
        genai.configure(api_key=self.gemini_config.api_key)
        self.model = genai.GenerativeModel(
            self.gemini_config.model,
            generation_config=genai.types.GenerationConfig(
                temperature=self.gemini_config.temperature,
                max_output_tokens=self.gemini_config.max_tokens,
            )
        )

    def _create_system_prompt(self) -> str:
        return """You are a Playwright browser automation expert. Convert user requests into JSON action plans.

CRITICAL: You must ONLY return valid JSON. No explanations, no markdown, no code blocks - just pure JSON.

Available Actions:
1. navigate_to_page: {"action": "navigate_to_page", "url": "string", "selector": null, "text": null, "key": null, "direction": null, "amount": null, "timeout": null}
2. click_element: {"action": "click_element", "selector": "string", "url": null, "text": null, "key": null, "direction": null, "amount": null, "timeout": null}
3. type_text: {"action": "type_text", "selector": "string", "text": "string", "url": null, "key": null, "direction": null, "amount": null, "timeout": null}
4. take_screenshot: {"action": "take_screenshot", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}
5. wait_for_element: {"action": "wait_for_element", "selector": "string", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": 5000}
6. verify_login_success: {"action": "verify_login_success", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}

E-commerce Site Selectors (localhost:3333):
- Email input: 'input[type="email"]' or '#email'
- Password input: 'input[type="password"]' or '#password'  
- Login button: 'button[type="submit"]' or '#loginButton'
- Search input: '#searchInput'
- Products: '.product-card', '.add-to-cart'
- Cart: '#cartIcon'

Example for "login with admin@styleshop.com and admin123":
{"actions": [
  {"action": "navigate_to_page", "url": "http://localhost:3333/login.html", "selector": null, "text": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "wait_for_element", "selector": "input[type='email']", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": 5000},
  {"action": "type_text", "selector": "input[type='email']", "text": "admin@styleshop.com", "url": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "type_text", "selector": "input[type='password']", "text": "admin123", "url": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "click_element", "selector": "button[type='submit']", "url": null, "text": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "verify_login_success", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "take_screenshot", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}
]}

RULES:
- Return ONLY valid JSON with "actions" array
- ALL unused fields must be null
- Use localhost:3333 for demo site URLs
- Break complex tasks into simple steps
- Always wait for elements before interacting

Convert this request to JSON actions:"""

    async def generate_action_plan(self, user_request: str) -> Dict[str, Any]:
        try:
            prompt = f"{self._create_system_prompt()}\n\nUser Request: {user_request}"
            
            logger.info(f"🤖 Generating action plan for: {user_request}")

            max_retries = 3
            response_text = ""
            
            for attempt in range(max_retries):
                try:
                    chat = self.model.start_chat()
                    response = chat.send_message(prompt)
                    
                    response_text = ""
                    if hasattr(response, 'parts'):
                        for part in response.parts:
                            if hasattr(part, 'text') and part.text:
                                response_text += part.text
                            elif hasattr(part, 'function_call'):
                                raise ValueError("Function call detected, need to retry")
                    else:
                        response_text = str(response.text) if hasattr(response, 'text') else str(response)
                    
                    if not response_text:
                        raise ValueError("Empty response from Gemini")
                    
                    break
                    
                except Exception as e:
                    if "function_call" in str(e) or "Could not convert" in str(e):
                        if attempt == max_retries - 1:
                            # Fallback plans
                            if "login" in user_request.lower():
                                response_text = '{"actions": [{"action": "navigate_to_page", "url": "http://localhost:3333/login.html", "selector": null, "text": null, "key": null, "direction": null, "amount": null, "timeout": null}, {"action": "wait_for_element", "selector": "input[type=\'email\']", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": 5000}, {"action": "type_text", "selector": "input[type=\'email\']", "text": "admin@styleshop.com", "url": null, "key": null, "direction": null, "amount": null, "timeout": null}, {"action": "type_text", "selector": "input[type=\'password\']", "text": "admin123", "url": null, "key": null, "direction": null, "amount": null, "timeout": null}, {"action": "click_element", "selector": "button[type=\'submit\']", "url": null, "text": null, "key": null, "direction": null, "amount": null, "timeout": null}, {"action": "verify_login_success", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}, {"action": "take_screenshot", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}]}'
                                break
                            elif "screenshot" in user_request.lower():
                                response_text = '{"actions": [{"action": "take_screenshot", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}]}'
                                break
                            else:
                                raise e
                        await asyncio.sleep(1)
                        continue
                    else:
                        raise e

            # Clean response
            response_text = response_text.strip()
            if response_text.startswith("```json"):
                response_text = response_text.replace("```json", "").replace("```", "").strip()
            elif response_text.startswith("```"):
                response_text = response_text.replace("```", "").strip()

            # Parse JSON
            action_plan = json.loads(response_text)
            
            if "actions" not in action_plan:
                raise ValueError("Response must contain 'actions' array")

            logger.info(f"✅ Generated {len(action_plan['actions'])} actions")
            return action_plan

        except json.JSONDecodeError as e:
            logger.error(f"❌ JSON parsing error: {e}")
            fallback_action = "take_screenshot"
            if "login" in user_request.lower():
                fallback_action = "navigate_to_page"
            
            return {
                "actions": [{
                    "action": fallback_action, 
                    "url": "http://localhost:3333" if fallback_action == "navigate_to_page" else None,
                    "selector": None, "text": None, "key": None, 
                    "direction": None, "amount": None, "timeout": None
                }]
            }
        except Exception as e:
            logger.error(f"❌ Action plan generation failed: {e}")
            return {
                "actions": [{
                    "action": "take_screenshot", 
                    "selector": None, "text": None, "url": None, 
                    "key": None, "direction": None, "amount": None, "timeout": None
                }]
            }

    async def process_request(self, user_request: str) -> Dict[str, Any]:
        """Main method to process natural language requests"""
        start_time = time.time()

        try:
            logger.info(f"🚀 Processing request: '{user_request}'")

            # Generate action plan
            action_plan = await self.generate_action_plan(user_request)
            
            if not action_plan.get("actions"):
                return {
                    "success": False,
                    "user_request": user_request,
                    "error": "No actions generated",
                    "execution_time_ms": (time.time() - start_time) * 1000
                }

            # Execute actions via MCP (using fixed client)
            async with MCPClient(self.mcp_config) as mcp_client:
                execution_result = await mcp_client.execute_actions(action_plan["actions"])
                
                execution_time_ms = (time.time() - start_time) * 1000
                
                result = {
                    "success": execution_result.get("success", False),
                    "user_request": user_request,
                    "summary": execution_result.get("message", "Action execution completed"),
                    "action_plan": action_plan,
                    "execution_result": execution_result,
                    "execution_time_ms": execution_time_ms
                }

                if not result["success"]:
                    logger.warning(f"⚠️ Request failed - Details: {execution_result}")
                else:
                    logger.info(f"✅ Request completed successfully in {execution_time_ms:.1f}ms")

                return result

        except Exception as e:
            execution_time_ms = (time.time() - start_time) * 1000
            logger.error(f"❌ Request processing failed: {e}")
            
            return {
                "success": False,
                "user_request": user_request,
                "error": "Request processing failed", 
                "details": str(e),
                "execution_time_ms": execution_time_ms
            }

# --- Flask App Setup ---
app = Flask(__name__)
CORS(app)

# Global orchestrator instance
orchestrator = None

def initialize_orchestrator():
    """Initializes the orchestrator with error handling."""
    global orchestrator
    try:
        if not os.getenv("GEMINI_API_KEY"):
            logger.error("❌ GEMINI_API_KEY not found. Set it as environment variable.")
            return False
        orchestrator = PlaywrightMCPOrchestrator()
        logger.info("✅ Orchestrator initialized successfully.")
        return True
    except Exception as e:
        logger.error(f"❌ Failed to initialize orchestrator: {e}")
        return False

# --- Flask Routes ---
@app.route('/')
def dashboard():
    """Serves the main dashboard.html file."""
    return send_file('dashboard.html')

@app.route('/api/health', methods=['GET'])
def health_check():
    """Health check endpoint to verify server status."""
    mcp_status = "offline"
    try:
        async def check_mcp():
            try:
                async with aiohttp.ClientSession(
                    headers={'Accept': 'application/json, text/event-stream'}
                ) as session:
                    async with session.get(
                        'http://localhost:3333/health', 
                        timeout=aiohttp.ClientTimeout(total=3)
                    ) as response:
                        if response.status == 200:
                            return "online"
                        return "error"
            except:
                return "offline"
        
        mcp_status = asyncio.run(check_mcp())
    except:
        mcp_status = "offline"
    
    return jsonify({
        "api_server": "running",
        "orchestrator": "initialized" if orchestrator else "not_initialized", 
        "mcp_server": mcp_status,
        "gemini_api_key": "configured" if os.getenv("GEMINI_API_KEY") else "missing"
    })

@app.route('/api/execute', methods=['POST'])
def execute_automation():
    """API endpoint to execute a natural language command."""
    if not orchestrator:
        return jsonify({
            "success": False, 
            "error": "Orchestrator not initialized. Check GEMINI_API_KEY environment variable."
        }), 500

    data = request.get_json()
    if not data or 'prompt' not in data:
        return jsonify({
            "success": False, 
            "error": "Request body must contain a 'prompt' field."
        }), 400

    prompt = data['prompt'].strip()
    if not prompt:
        return jsonify({
            "success": False, 
            "error": "Prompt cannot be empty."
        }), 400
    
    try:
        logger.info(f"🎯 API executing prompt: {prompt}")
        result = asyncio.run(orchestrator.process_request(prompt))
        logger.info(f"📊 API result - Success: {result.get('success', False)}")
        return jsonify(result)
    except Exception as e:
        logger.error(f"❌ API execution error: {e}")
        logger.error(f"❌ Traceback: {traceback.format_exc()}")
        return jsonify({
            "success": False, 
            "error": "Internal server error during execution.", 
            "details": str(e)
        }), 500

# --- Main Execution ---
if __name__ == "__main__":
    logger.info("🚀 Starting Flask application...")
    
    if initialize_orchestrator():
        logger.info("🌐 Starting Flask server on http://localhost:5000")
        app.run(host="0.0.0.0", port=5000, debug=True)
    else:
        logger.error("❌ Cannot start app - orchestrator initialization failed")
        sys.exit(1)
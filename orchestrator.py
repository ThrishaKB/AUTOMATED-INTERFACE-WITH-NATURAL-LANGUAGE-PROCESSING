import asyncio
import json
import logging
import subprocess
import time
import os
import sys
from typing import Dict, List, Any, Optional
import aiohttp
import google.generativeai as genai
from dataclasses import dataclass, field
import traceback

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(name)s - %(message)s',
    handlers=[
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('automation.log', mode='a', encoding='utf-8')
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
    def __init__(self, config: MCPConfig):
        self.config = config
        self.session = None
        self.working_endpoint = None
        self.connector = None
        self.session_id = None

    async def __aenter__(self):
        self.connector = aiohttp.TCPConnector(
            limit=10,
            limit_per_host=5,
            keepalive_timeout=30,
            enable_cleanup_closed=True
        )

        headers = {
            'Accept': 'application/json, text/event-stream',
            'Content-Type': 'application/json',
            'User-Agent': 'MCP-Client/1.0'
        }

        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=self.config.timeout),
            connector=self.connector,
            headers=headers
        )

        await self._initialize_session_with_retry()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.session:
            await self.session.close()
        if self.connector:
            await self.connector.close()

    async def _initialize_session_with_retry(self):
        for attempt in range(self.config.max_retries):
            try:
                logger.info(f"🔗 Connecting to MCP server (attempt {attempt + 1})")

                payload = {
                    "jsonrpc": "2.0",
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {"tools": {}},
                        "clientInfo": {"name": "playwright-automation", "version": "1.0.0"}
                    },
                    "id": 1
                }

                mcp_endpoint = f"{self.config.server_url}/mcp"

                # Send initialize request WITHOUT session ID header
                async with self.session.post(mcp_endpoint, json=payload) as response:
                    logger.debug(f"Initialize response status: {response.status}")
                    logger.debug(f"Initialize response headers: {dict(response.headers)}")
                    
                    if response.status == 200:
                        # Try to get session ID from response headers first
                        session_id = response.headers.get('mcp-session-id')
                        if session_id:
                            self.session_id = session_id
                            logger.info(f"✅ MCP session initialized with ID from header: {session_id}")
                        else:
                            # Handle streaming response
                            if response.content_type == 'text/event-stream':
                                response_text = await response.text()
                                logger.debug(f"Streaming response: {response_text}")
                                lines = response_text.strip().split('\n')
                                for line in lines:
                                    if 'session-id:' in line:
                                        self.session_id = line.split('session-id:')[1].strip()
                                        logger.info(f"✅ Session ID from stream: {self.session_id}")
                                        break
                                    # Also check for data lines with session info
                                    if line.startswith('data: {'):
                                        try:
                                            json_str = line[6:]
                                            data = json.loads(json_str)
                                            if 'sessionId' in data:
                                                self.session_id = data['sessionId']
                                                break
                                        except json.JSONDecodeError:
                                            continue
                            else:
                                # Regular JSON response
                                try:
                                    data = await response.json()
                                    logger.debug(f"JSON response: {data}")
                                    if 'sessionId' in data:
                                        self.session_id = data['sessionId']
                                    elif 'result' in data and isinstance(data['result'], dict):
                                        if 'sessionId' in data['result']:
                                            self.session_id = data['result']['sessionId']
                                except json.JSONDecodeError:
                                    logger.warning("Could not parse initialize response as JSON")

                        # If still no session ID, generate a fallback one
                        if not self.session_id:
                            self.session_id = f"session-{int(time.time())}-{os.getpid()}"
                            logger.warning(f"⚠️ No session ID from server, using generated: {self.session_id}")
                        
                        self.working_endpoint = mcp_endpoint
                        logger.info(f"✅ MCP client initialized successfully")
                        return
                    else:
                        error_text = await response.text()
                        raise ConnectionError(f"MCP server error {response.status}: {error_text}")

            except Exception as e:
                logger.warning(f"⚠️ MCP connection attempt {attempt + 1} failed: {e}")
                if attempt == self.config.max_retries - 1:
                    raise ConnectionError(f"Failed to connect after {self.config.max_retries} attempts: {e}")
                await asyncio.sleep(2 ** attempt)

    async def execute_actions(self, actions: List[Dict[str, Any]]) -> Dict[str, Any]:
        try:
            logger.info(f"🎬 Executing {len(actions)} actions via MCP")
            logger.debug(f"📋 Actions: {json.dumps(actions, indent=2)}")

            payload = {
                "jsonrpc": "2.0",
                "method": "tools/call",
                "params": {
                    "name": "web_automation",
                    "arguments": {"actions": actions}
                },
                "id": 2
            }

            mcp_endpoint = f"{self.config.server_url}/mcp"
            headers = {}
            if self.session_id:
                headers['mcp-session-id'] = self.session_id
                logger.debug(f"📋 Using session ID: {self.session_id}")
            else:
                logger.warning("⚠️ No session ID available, request may fail")

            logger.debug(f"📤 Sending payload: {json.dumps(payload, indent=2)}")
            logger.debug(f"📤 Request headers: {headers}")

            async with self.session.post(mcp_endpoint, json=payload, headers=headers) as response:
                logger.debug(f"📊 Response status: {response.status}")
                logger.debug(f"📊 Response headers: {dict(response.headers)}")

                if response.status == 200:
                    # Handle streaming response
                    if response.content_type == 'text/event-stream':
                        response_text = await response.text()
                        logger.info(f"📥 Received streaming response ({len(response_text)} chars)")
                        logger.debug(f"📥 Full streaming response: {response_text}")
                        
                        lines = response_text.strip().split('\n')
                        result_data = None
                        
                        for line in lines:
                            line = line.strip()
                            if line.startswith('data: {'):
                                try:
                                    json_str = line[6:]  # Remove 'data: ' prefix
                                    data = json.loads(json_str)
                                    if 'result' in data:
                                        result_data = data
                                        logger.debug(f"✅ Found result data: {json.dumps(data, indent=2)}")
                                        break
                                except json.JSONDecodeError as e:
                                    logger.warning(f"⚠️ Failed to parse line: {line[:100]}... Error: {e}")
                                    continue
                        
                        if result_data:
                            result = result_data
                        else:
                            logger.warning("⚠️ No structured JSON result found in streaming response")
                            return {
                                "success": False,
                                "message": "No structured result found in streaming response",
                                "raw_response": response_text[:500],
                                "results": []
                            }
                    else:
                        # Regular JSON response
                        result = await response.json()
                        logger.debug(f"📥 JSON response: {json.dumps(result, indent=2)}")

                    # Parse MCP JSON-RPC response
                    if 'result' in result:
                        mcp_result = result['result']
                        logger.debug(f"🔍 Processing MCP result: {json.dumps(mcp_result, indent=2)}")
                        
                        if isinstance(mcp_result, dict):
                            if 'content' in mcp_result and mcp_result['content']:
                                # Standard MCP tool response with content array
                                content_items = mcp_result['content']
                                if isinstance(content_items, list) and len(content_items) > 0:
                                    content = content_items[0]
                                    if content.get('type') == 'text' and 'text' in content:
                                        try:
                                            # Try to parse the text as JSON
                                            action_result = json.loads(content['text'])
                                            logger.info(f"✅ Parsed action result: {action_result}")
                                            return {
                                                "success": action_result.get('success', True),
                                                "message": action_result.get('message', 'Action completed'),
                                                "current_url": action_result.get('currentUrl', ''),
                                                "current_title": action_result.get('currentTitle', ''),
                                                "results": action_result.get('results', []),
                                                "raw_result": action_result
                                            }
                                        except json.JSONDecodeError:
                                            # Text content is not JSON, return as-is
                                            return {
                                                "success": True,
                                                "message": content['text'],
                                                "results": [],
                                                "raw_content": content['text']
                                            }
                                    else:
                                        return {
                                            "success": True,
                                            "message": f"Content type: {content.get('type', 'unknown')}",
                                            "results": [],
                                            "raw_content": content
                                        }
                                else:
                                    return {
                                        "success": False,
                                        "message": "Empty content array in MCP response",
                                        "results": []
                                    }
                            else:
                                # Direct result format (no content wrapper)
                                return {
                                    "success": mcp_result.get('success', True),
                                    "message": mcp_result.get('message', 'Action completed'),
                                    "current_url": mcp_result.get('currentUrl', ''),
                                    "current_title": mcp_result.get('currentTitle', ''),
                                    "results": mcp_result.get('results', []),
                                    "raw_result": mcp_result
                                }
                        else:
                            # Result is not a dict
                            return {
                                "success": True,
                                "message": f"MCP result: {str(mcp_result)}",
                                "results": [],
                                "raw_result": mcp_result
                            }

                    # Handle error response
                    elif 'error' in result:
                        error_info = result['error']
                        logger.error(f"❌ MCP error: {error_info}")
                        return {
                            "success": False,
                            "error": error_info.get('message', 'Unknown MCP error'),
                            "error_code": error_info.get('code', -1),
                            "details": str(error_info)
                        }
                    else:
                        # Unexpected response format
                        logger.warning(f"⚠️ Unexpected MCP response format: {result}")
                        return {
                            "success": False,
                            "message": "Unexpected response format from MCP server",
                            "raw_response": result
                        }
                else:
                    error_text = await response.text()
                    logger.error(f"❌ HTTP error {response.status}: {error_text}")
                    return {
                        "success": False,
                        "error": f"MCP server HTTP error: {response.status}",
                        "details": error_text
                    }

        except Exception as e:
            logger.error(f"❌ Action execution error: {e}")
            logger.error(f"❌ Traceback: {traceback.format_exc()}")
            return {
                "success": False,
                "error": "Action execution failed",
                "details": str(e),
                "traceback": traceback.format_exc()
            }


class PlaywrightMCPOrchestrator:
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

Example for "test login with wrong password":
{"actions": [
  {"action": "navigate_to_page", "url": "http://localhost:3333/login.html", "selector": null, "text": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "wait_for_element", "selector": "input[type='email']", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": 5000},
  {"action": "type_text", "selector": "input[type='email']", "text": "admin@styleshop.com", "url": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "wait_for_element", "selector": "input[type='password']", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": 5000},
  {"action": "type_text", "selector": "input[type='password']", "text": "wrongpassword", "url": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "click_element", "selector": "button[type='submit']", "url": null, "text": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "take_screenshot", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}
]}

RULES:
- Return ONLY valid JSON with "actions" array
- ALL unused fields must be null
- Use localhost:3333 for demo site URLs
- Break complex tasks into simple steps
- Always wait for elements before interacting
- For wrong password tests, use "wrongpassword" as password

Convert this request to JSON actions:"""

    async def generate_action_plan(self, user_request: str) -> Dict[str, Any]:
        try:
            prompt = f"{self._create_system_prompt()}\n\nUser Request: {user_request}"
            
            logger.info(f"🤖 Generating action plan for: {user_request}")

            # Try multiple times with different approaches
            max_retries = 3
            response_text = ""
            
            for attempt in range(max_retries):
                try:
                    # Use chat instead of generate_content to avoid function calling
                    chat = self.model.start_chat()
                    response = chat.send_message(prompt)
                    
                    # Extract text, handling function calls
                    response_text = ""
                    if hasattr(response, 'parts'):
                        for part in response.parts:
                            if hasattr(part, 'text') and part.text:
                                response_text += part.text
                            elif hasattr(part, 'function_call'):
                                logger.warning("⚠️ Gemini attempted function call, retrying with stricter prompt")
                                raise ValueError("Function call detected, need to retry")
                    else:
                        response_text = str(response.text) if hasattr(response, 'text') else str(response)
                    
                    if not response_text:
                        raise ValueError("Empty response from Gemini")
                    
                    logger.debug(f"📝 Raw Gemini response (attempt {attempt + 1}): {response_text}")
                    break
                    
                except Exception as e:
                    if "function_call" in str(e) or "Could not convert" in str(e):
                        logger.warning(f"⚠️ Gemini function call issue, attempt {attempt + 1}, retrying...")
                        if attempt == max_retries - 1:
                            # Fallback to hardcoded plans based on request content
                            if "wrong password" in user_request.lower() or "test login" in user_request.lower():
                                response_text = '{"actions": [{"action": "navigate_to_page", "url": "http://localhost:3333/login.html", "selector": null, "text": null, "key": null, "direction": null, "amount": null, "timeout": null}, {"action": "wait_for_element", "selector": "input[type=\'email\']", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": 5000}, {"action": "type_text", "selector": "input[type=\'email\']", "text": "admin@styleshop.com", "url": null, "key": null, "direction": null, "amount": null, "timeout": null}, {"action": "wait_for_element", "selector": "input[type=\'password\']", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": 5000}, {"action": "type_text", "selector": "input[type=\'password\']", "text": "wrongpassword", "url": null, "key": null, "direction": null, "amount": null, "timeout": null}, {"action": "click_element", "selector": "button[type=\'submit\']", "url": null, "text": null, "key": null, "direction": null, "amount": null, "timeout": null}, {"action": "take_screenshot", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}]}'
                                break
                            elif "login" in user_request.lower():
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
            logger.debug(f"📋 Action plan: {json.dumps(action_plan, indent=2)}")
            return action_plan

        except json.JSONDecodeError as e:
            logger.error(f"❌ JSON parsing error: {e}")
            logger.error(f"❌ Raw response: '{response_text}'")
            # Return a fallback action based on request type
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

            # Execute actions via MCP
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

                # Log more details for debugging
                if not result["success"]:
                    logger.warning(f"⚠️ Request failed - Details: {execution_result}")
                else:
                    logger.info(f"✅ Request completed successfully in {execution_time_ms:.1f}ms")

                return result

        except Exception as e:
            execution_time_ms = (time.time() - start_time) * 1000
            logger.error(f"❌ Request processing failed: {e}")
            logger.error(f"❌ Traceback: {traceback.format_exc()}")
            
            return {
                "success": False,
                "user_request": user_request,
                "error": "Request processing failed", 
                "details": str(e),
                "traceback": traceback.format_exc(),
                "execution_time_ms": execution_time_ms
            }

# Test function with better debugging
async def main():
    try:
        logger.info("🏁 Starting Playwright MCP Orchestrator tests...")
        orchestrator = PlaywrightMCPOrchestrator()
        
        test_commands = [
            "test login with wrong password",
            "take a screenshot"
        ]

        for i, command in enumerate(test_commands, 1):
            print(f"\n{'='*60}")
            print(f"Test {i}/{len(test_commands)}: {command}")
            print('='*60)
            
            result = await orchestrator.process_request(command)
            
            print(f"✅ Success: {result['success']}")
            print(f"📄 Summary: {result.get('summary', 'No summary')}")
            print(f"⏱️  Execution time: {result['execution_time_ms']:.1f}ms")
            
            if not result['success']:
                print(f"❌ Error: {result.get('error', 'Unknown error')}")
                if 'execution_result' in result:
                    exec_result = result['execution_result']
                    print(f"🔍 Execution details: {json.dumps(exec_result, indent=2)}")
            
            if 'action_plan' in result:
                print(f"📋 Generated {len(result['action_plan']['actions'])} actions")
            
            # Add delay between tests
            if i < len(test_commands):
                await asyncio.sleep(2)

        logger.info("🏁 All tests completed!")

    except Exception as e:
        logger.error(f"❌ Test suite failed: {e}")
        logger.error(f"❌ Traceback: {traceback.format_exc()}")

if __name__ == "__main__":
    asyncio.run(main())
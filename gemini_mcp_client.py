import asyncio
import json
import logging
import subprocess
import time
import os
import sys  # Added for logging configuration
from typing import Dict, List, Any, Optional
import aiohttp
import google.generativeai as genai
from dataclasses import dataclass, field
import traceback

# Configure logging with better formatting
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(name)s - %(message)s',
    handlers=[
        # Use sys.stdout and set encoding for console output
        logging.StreamHandler(sys.stdout),
        logging.FileHandler('automation.log', mode='a', encoding='utf-8')
    ]
)
logger = logging.getLogger(__name__)

@dataclass
class MCPConfig:
    server_url: str = "http://localhost:3333"
    timeout: int = 60  # Increased timeout
    max_retries: int = 3

@dataclass
class GeminiConfig:
    api_key: str = field(default_factory=lambda: os.getenv("GEMINI_API_KEY", ""))
    model: str = "gemini-1.5-flash"   # or "gemini-1.5-pro"
    temperature: float = 0.3
    max_tokens: int = 2000

    def __post_init__(self):
        if not self.api_key:
            raise ValueError(
                "Gemini API key is required. Set GEMINI_API_KEY environment variable or pass api_key parameter.\n"
                "Get your API key from: https://aistudio.google.com/"
            )

class GeminiActionPlanner:
    def __init__(self, config: GeminiConfig):
        self.config = config
        genai.configure(api_key=config.api_key)
        self.model = genai.GenerativeModel(config.model)

        self.system_prompt = """You are a Playwright browser automation expert specializing in e-commerce website testing. Convert user requests into structured JSON actions.

Available Actions:
1. navigate_to_page: {"action": "navigate_to_page", "selector": null, "text": null, "url": "string", "key": null, "direction": null, "amount": null, "timeout": null}
2. click_element: {"action": "click_element", "selector": "string", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}
3. type_text: {"action": "type_text", "selector": "string", "text": "string", "url": null, "key": null, "direction": null, "amount": null, "timeout": null}
4. press_key: {"action": "press_key", "selector": null, "text": null, "url": null, "key": "Enter|Tab|Escape|ArrowDown|ArrowUp|etc", "direction": null, "amount": null, "timeout": null}
5. take_screenshot: {"action": "take_screenshot", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}
6. wait_for_element: {"action": "wait_for_element", "selector": "string", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": 5000}
7. scroll_page: {"action": "scroll_page", "selector": null, "text": null, "url": null, "key": null, "direction": "down|up", "amount": 500, "timeout": null}
8. get_text: {"action": "get_text", "selector": "string", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}
9. wait_and_click: {"action": "wait_and_click", "selector": "string", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": 5000}
10. verify_login_success: {"action": "verify_login_success", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}
11. verify_element_exists: {"action": "verify_element_exists", "selector": "string", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": 3000}
12. verify_text_contains: {"action": "verify_text_contains", "selector": "string", "text": "string", "url": null, "key": null, "direction": null, "amount": null, "timeout": null}

E-commerce Website Selectors (for localhost:3333):
- Login form: email field 'input[type="email"]', password field 'input[type="password"]', submit button 'button[type="submit"]'
- Search: search input '#searchInput', search button '#searchBtn'
- Categories: '.category-card[data-category="dresses"]', '.category-card[data-category="accessories"]', '.category-card[data-category="shoes"]', '.category-card[data-category="jewelry"]'
- Products: '.product-card', '.add-to-cart', '.product-name'
- Cart: '#cartIcon', '.cart-count'
- Navigation: '#logout', 'a:has-text("Shop")'

Smart Testing Rules:
- Always wait for elements before interacting with them
- Use verify actions to confirm expected outcomes
- Take screenshots at key moments (after login, cart updates, errors)
- For login testing, always verify success/failure with verify_login_success or error message checks
- For shopping flows, verify cart count updates after adding items
- Handle both positive and negative test scenarios

Example for "login with valid credentials":
{"actions": [
  {"action": "navigate_to_page", "selector": null, "text": null, "url": "http://localhost:3333/login.html", "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "wait_for_element", "selector": "input[type='email']", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": 5000},
  {"action": "type_text", "selector": "input[type='email']", "text": "admin@styleshop.com", "url": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "type_text", "selector": "input[type='password']", "text": "admin123", "url": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "click_element", "selector": "button[type='submit']", "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "verify_login_success", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null},
  {"action": "take_screenshot", "selector": null, "text": null, "url": null, "key": null, "direction": null, "amount": null, "timeout": null}
]}

Rules:
- Return ONLY valid JSON with an "actions" array
- Use specific CSS selectors when possible
- Break complex tasks into simple sequential actions
- Always include ALL required fields for each action, set unused fields to null
- For e-commerce testing, always verify expected outcomes
- Use localhost:3333 as the base URL for demo pages

Convert this user request to actions:
"""

    async def generate_action_plan(self, user_request: str) -> Dict[str, Any]:
        try:
            prompt = f"{self.system_prompt}\n\nUser Request: {user_request}"

            logger.info(f"🤖 Generating action plan for: {user_request}")

            # Add retry logic for Gemini API calls
            max_retries = 3
            for attempt in range(max_retries):
                try:
                    convo = self.model.start_chat()
                    response = convo.send_message(
                        prompt,
                        generation_config=genai.types.GenerationConfig(
                            temperature=self.config.temperature,
                            max_output_tokens=self.config.max_tokens,
                        )
                    )
                    response_text = response.text.strip()
                    break
                except Exception as e:
                    if attempt == max_retries - 1:
                        raise e
                    logger.warning(f"⚠️ Gemini API attempt {attempt + 1} failed: {e}, retrying...")
                    await asyncio.sleep(2 ** attempt)  # Exponential backoff

            logger.debug(f"📝 Raw Gemini response: {response_text}")

            # Clean up markdown formatting
            if response_text.startswith("```json"):
                response_text = response_text.replace("```json", "").replace("```", "").strip()
            elif response_text.startswith("```"):
                response_text = response_text.replace("```", "").strip()

            # Parse JSON response
            action_plan = json.loads(response_text)

            if "actions" not in action_plan:
                raise ValueError("Response must contain 'actions' array")

            if not action_plan["actions"]:
                logger.warning("Generated actions array is empty.")
                return {"actions": []}

            logger.info(f"✅ Generated {len(action_plan['actions'])} actions")

            # Log each action for debugging
            for i, action in enumerate(action_plan['actions'], 1):
                logger.debug(f"   Action {i}: {action['action']}")

            return action_plan

        except json.JSONDecodeError as e:
            logger.error(f"❌ JSON parsing error: {e}")
            logger.error(f"❌ Raw response that caused error: '{response_text}'")
            return {"actions": [{"action": "error", "params": {"message": f"JSON parsing error from AI: {e}", "raw_response": response_text}}]}

        except Exception as e:
            logger.error(f"❌ Gemini API or general planning error: {e}")
            return {"actions": [{"action": "error", "params": {"message": f"AI planning failed: {str(e)}"}}]}

class MCPClient:
    def __init__(self, config: MCPConfig):
        self.config = config
        self.session = None
        self.session_id = None
        self.connector = None

    async def __aenter__(self):
        # Create connector with proper settings
        self.connector = aiohttp.TCPConnector(
            limit=10,
            limit_per_host=5,
            keepalive_timeout=30,
            enable_cleanup_closed=True
        )

        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=self.config.timeout),
            connector=self.connector
        )

        # Initialize MCP session with retries
        await self._initialize_session_with_retry()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.session:
            await self.session.close()
        if self.connector:
            await self.connector.close()

    async def _initialize_session_with_retry(self):
        """Initialize MCP session with retry logic"""
        for attempt in range(self.config.max_retries):
            try:
                logger.info(f"🔗 Attempting to connect to MCP server (attempt {attempt + 1})")

                # Corrected endpoint and method for MCP session initialization
                async with self.session.post(f"{self.config.server_url}/mcp", json={"method": "initialize"}) as response:
                    if response.status == 200:
                        data = await response.json()
                        self.session_id = data.get('session_id')
                        if self.session_id: # Check for session_id explicitly
                            logger.info(f"✅ MCP session initialized: {self.session_id}")
                            return
                        else:
                            # If 200 but no session_id, it's a server logic error
                            error_detail = await response.text()
                            logger.error(f"❌ MCP server responded 200 but no session_id in payload: {error_detail}")
                            raise ConnectionError(f"MCP server initialization successful, but no session ID received.")
                    else:
                        # Log HTTP status and response body for non-200 responses
                        error_text = await response.text()
                        logger.error(f"❌ MCP server returned status {response.status}: {error_text}")
                        # Raise ClientResponseError with more details if possible
                        # Avoid accessing response.request_info.real_url directly here to prevent NoneType errors during logging
                        raise aiohttp.ClientResponseError(
                            # Pass relevant parts of the response object, omitting potentially None attributes
                            None, None, status=response.status,
                            message=f"Server returned status {response.status}",
                            headers=response.headers,
                        )

            except aiohttp.ClientConnectorError as e: # Catch connection errors specifically
                logger.warning(f"⚠️ MCP connection attempt {attempt + 1} failed: ClientConnectorError: {e}")
                if attempt == self.config.max_retries - 1:
                    raise ConnectionError(f"Failed to connect to MCP server after {self.config.max_retries} attempts due to connection error: {e}")
                await asyncio.sleep(2 ** attempt)  # Exponential backoff
            except aiohttp.ClientResponseError as e: # Catch response errors specifically
                logger.warning(f"⚠️ MCP connection attempt {attempt + 1} failed: ClientResponseError: {e.status} - {e.message}")
                if attempt == self.config.max_retries - 1:
                    raise ConnectionError(f"Failed to connect to MCP server after {self.config.max_retries} attempts due to server response error: {e.status} - {e.message}")
                await asyncio.sleep(2 ** attempt)  # Exponential backoff
            except Exception as e: # Catch any other general exceptions
                logger.warning(f"⚠️ MCP connection attempt {attempt + 1} failed with unexpected error: {e}")
                if attempt == self.config.max_retries - 1:
                    raise ConnectionError(f"Failed to connect to MCP server after {self.config.max_retries} attempts due to unexpected error: {e}")
                await asyncio.sleep(2 ** attempt)  # Exponential backoff

    async def execute_action(self, action: Dict[str, Any]) -> Dict[str, Any]:
        """Execute a single action via MCP"""
        try:
            logger.info(f"🎬 Executing action: {action.get('action', 'unknown')}")

            payload = {
                "session_id": self.session_id,
                "action": action
            }

            async with self.session.post(
                f"{self.config.server_url}/execute",
                json=payload,
                headers={'Content-Type': 'application/json'}
            ) as response:

                if response.status == 200:
                    result = await response.json()
                    logger.debug(f"📥 Action result: {result.get('success', False)}")
                    return result
                else:
                    error_text = await response.text()
                    logger.error(f"❌ MCP action failed with status {response.status}: {error_text}")
                    return {
                        "success": False,
                        "error": f"MCP server error: {response.status}",
                        "details": error_text
                    }

        except asyncio.TimeoutError:
            logger.error("⏰ Action execution timed out")
            return {
                "success": False,
                "error": "Action execution timed out",
                "details": f"Action took longer than {self.config.timeout} seconds"
            }
        except Exception as e:
            logger.error(f"❌ Action execution error: {e}")
            return {
                "success": False,
                "error": "Action execution failed",
                "details": str(e)
            }

    async def get_page_info(self) -> Dict[str, Any]:
        """Get current page information"""
        try:
            payload = {"session_id": self.session_id}

            async with self.session.get(
                f"{self.config.server_url}/page-info",
                params=payload
            ) as response:

                if response.status == 200:
                    data = await response.json() # Store the json response
                    logger.debug(f"MCP /page-info successful: {data}") # Log the successful data
                    return data # Return the data
                else:
                    error_text = await response.text()
                    logger.error(f"Failed to get page info: {response.status}, response: {error_text}") # Log more details
                    return {"error": f"Failed to get page info: {response.status}", "details": error_text}

        except Exception as e:
            logger.error(f"❌ Failed to get page info: {e}")
            return {"error": str(e)}

class PlaywrightMCPOrchestrator:
    def __init__(self, gemini_config: GeminiConfig = None, mcp_config: MCPConfig = None):
        self.gemini_config = gemini_config or GeminiConfig()
        self.mcp_config = mcp_config or MCPConfig()
        self.planner = GeminiActionPlanner(self.gemini_config)

    async def process_natural_language_request(self, user_request: str) -> Dict[str, Any]:
        """Process a natural language request and execute browser automation"""
        start_time = time.time()

        try:
            logger.info(f"🚀 Processing request: '{user_request}'")

            # Step 1: Generate action plan using Gemini
            action_plan = await self.planner.generate_action_plan(user_request)

            if not action_plan.get("actions"):
                return {
                    "success": False,
                    "user_request": user_request,
                    "error": "No actions generated",
                    "action_plan": action_plan,
                    "execution_time_ms": (time.time() - start_time) * 1000
                }

            # Step 2: Execute actions via MCP
            async with MCPClient(self.mcp_config) as mcp_client:
                execution_results = []
                successful_actions = 0

                for i, action in enumerate(action_plan["actions"], 1):
                    logger.info(f"📋 Executing step {i}/{len(action_plan['actions'])}: {action.get('action')}")

                    result = await mcp_client.execute_action(action)
                    execution_results.append(result)

                    if result.get("success", False):
                        successful_actions += 1
                    else:
                        logger.warning(f"⚠️ Action {i} failed: {result.get('error', 'Unknown error')}")
                        # Continue execution even if one action fails

                # Step 3: Get final page information
                page_info = await mcp_client.get_page_info()
                logger.debug(f"Received page_info from MCPClient: {page_info}")

                # If page_info itself indicates an error, reflect that in the overall result
                if page_info and page_info.get('error'): # Check if page_info has an error or is None
                    logger.error(f"Failed to get valid page information, reporting as part of result: {page_info}")
                    # You might want to set overall_success to False here too, depending on severity
                    # For now, it proceeds, but logging helps debug the 'NoneType'

                # Step 4: Compile results
                execution_time_ms = (time.time() - start_time) * 1000
                overall_success = successful_actions > 0  # Success if at least one action succeeded

                result = {
                    "success": overall_success,
                    "user_request": user_request,
                    "summary": f"Executed {successful_actions}/{len(action_plan['actions'])} actions successfully",
                    "action_plan": action_plan,
                    "execution_result": {
                        "results": execution_results,
                        "successful_actions": successful_actions,
                        "total_actions": len(action_plan["actions"])
                    },
                    "page_info": page_info,
                    "execution_time_ms": execution_time_ms
                }

                logger.info(f"✅ Request completed in {execution_time_ms:.1f}ms - {successful_actions}/{len(action_plan['actions'])} actions successful")
                return result

        except Exception as e:
            execution_time_ms = (time.time() - start_time) * 1000
            logger.error(f"❌ Request processing failed: {e}")

            return {
                "success": False,
                "user_request": user_request,
                "error": "Request processing failed",
                "details": str(e),
                "traceback": traceback.format_exc(),
                "execution_time_ms": execution_time_ms
            }

# Example usage and testing
async def main():
    """Example usage of the orchestrator"""
    try:
        # Initialize orchestrator
        orchestrator = PlaywrightMCPOrchestrator()

        # Test commands
        test_commands = [
            "take a screenshot",
            "login with valid credentials",
            "go to google.com and search for playwright automation"
        ]

        for command in test_commands:
            print(f"\n{'='*60}")
            print(f"Testing: {command}")
            print('='*60)

            result = await orchestrator.process_natural_language_request(command)

            print(f"Success: {result['success']}")
            print(f"Summary: {result.get('summary', 'No summary')}")

            if result.get('page_info') and not result['page_info'].get('error'):
                print(f"Current page: {result['page_info'].get('title', 'Unknown')}")

            print(f"Execution time: {result['execution_time_ms']:.1f}ms")

    except Exception as e:
        print(f"Test failed: {e}")

if __name__ == "__main__":
    # Run the test
    asyncio.run(main())
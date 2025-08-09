#!/usr/bin/env python3

import asyncio
import json
import logging
import subprocess
import time
import uuid
from typing import Dict, List, Any, Optional
import google.generativeai as genai
from dataclasses import dataclass

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

@dataclass
class MCPConfig:
    server_command: str = "node mcp_server.js"
    timeout: int = 30
    max_retries: int = 3

@dataclass
class GeminiConfig:
    api_key: str = "AIzaSyCZcvnDssDL0omVzwdVtco7TzdCzaj_8Jw"
    model: str = "gemini-1.5-flash"
    temperature: float = 0.3
    max_tokens: int = 2000

class MCPClient:
    def __init__(self, config: MCPConfig):
        self.config = config
        self.process = None
        self.initialized = False

    async def __aenter__(self):
        await self.connect()
        return self

    async def __aexit__(self, *args):
        await self.disconnect()

    async def connect(self):
        """Start the MCP server process"""
        try:
            self.process = await asyncio.create_subprocess_exec(
                *self.config.server_command.split(),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE
            )
            logger.info("🚀 MCP server process started")
            
            # Initialize the MCP connection
            await self.initialize()
            
        except Exception as e:
            logger.error(f"❌ Failed to start MCP server: {e}")
            raise

    async def disconnect(self):
        """Stop the MCP server process"""
        if self.process:
            self.process.terminate()
            await self.process.wait()
            logger.info("🛑 MCP server process stopped")

    async def send_request(self, method: str, params: Dict = None) -> Dict:
        """Send a JSON-RPC request to the MCP server"""
        if not self.process:
            raise RuntimeError("MCP server not connected")

        request = {
            "jsonrpc": "2.0",
            "id": str(uuid.uuid4()),
            "method": method
        }
        
        if params:
            request["params"] = params

        # Send request
        request_json = json.dumps(request) + '\n'
        self.process.stdin.write(request_json.encode())
        await self.process.stdin.drain()

        # Read response
        response_line = await self.process.stdout.readline()
        if not response_line:
            raise RuntimeError("No response from MCP server")

        try:
            response = json.loads(response_line.decode().strip())
            
            if "error" in response:
                raise RuntimeError(f"MCP Error: {response['error']}")
            
            return response.get("result", response)
            
        except json.JSONDecodeError as e:
            logger.error(f"❌ Invalid JSON response: {response_line}")
            raise RuntimeError(f"Invalid JSON response: {e}")

    async def initialize(self):
        """Initialize the MCP connection"""
        try:
            result = await self.send_request("initialize", {
                "protocolVersion": "2024-11-05",
                "capabilities": {
                    "tools": {}
                },
                "clientInfo": {
                    "name": "python-mcp-client",
                    "version": "1.0.0"
                }
            })
            self.initialized = True
            logger.info("✅ MCP connection initialized")
            return result
        except Exception as e:
            logger.error(f"❌ MCP initialization failed: {e}")
            raise

    async def list_tools(self) -> List[Dict]:
        """List available tools from the MCP server"""
        result = await self.send_request("tools/list")
        return result.get("tools", [])

    async def call_tool(self, name: str, arguments: Dict = None) -> Dict:
        """Call a tool on the MCP server"""
        params = {
            "name": name
        }
        if arguments:
            params["arguments"] = arguments

        result = await self.send_request("tools/call", params)
        return result

class GeminiActionPlanner:
    def __init__(self, config: GeminiConfig):
        self.config = config
        genai.configure(api_key=config.api_key)
        self.model = genai.GenerativeModel(config.model)

        self.system_prompt = """You are a Playwright browser automation expert. Convert user requests into MCP tool calls.

Available MCP Tools:
1. navigate_to_page: {"name": "navigate_to_page", "arguments": {"url": "string"}}
2. click_element: {"name": "click_element", "arguments": {"selector": "string"}}
3. type_text: {"name": "type_text", "arguments": {"selector": "string", "text": "string"}}
4. press_key: {"name": "press_key", "arguments": {"key": "Enter|Tab|Escape|etc"}}
5. take_screenshot: {"name": "take_screenshot", "arguments": {}}
6. wait_for_element: {"name": "wait_for_element", "arguments": {"selector": "string", "timeout": 5000}}
7. scroll_page: {"name": "scroll_page", "arguments": {"direction": "down|up", "amount": 500}}
8. get_text: {"name": "get_text", "arguments": {"selector": "string"}}
9. get_page_info: {"name": "get_page_info", "arguments": {}}
10. smart_find_element: {"name": "smart_find_element", "arguments": {"description": "string"}}
11. analyze_page: {"name": "analyze_page", "arguments": {"goal": "string"}}

Google Search Best Practices:
- Use 'textarea[name="q"]' for Google search box
- After typing, use press_key with "Enter"
- Always wait_for_element before interacting

Rules:
- Return ONLY valid JSON with a "tool_calls" array
- Break complex tasks into sequential tool calls
- Use specific CSS selectors when possible

Example for "search google for cats":
{"tool_calls": [
  {"name": "navigate_to_page", "arguments": {"url": "https://google.com"}},
  {"name": "wait_for_element", "arguments": {"selector": "textarea[name='q']", "timeout": 5000}},
  {"name": "type_text", "arguments": {"selector": "textarea[name='q']", "text": "cats"}},
  {"name": "press_key", "arguments": {"key": "Enter"}}
]}

Convert this user request to tool calls:
"""

    async def generate_action_plan(self, user_request: str) -> Dict[str, Any]:
        try:
            prompt = f"{self.system_prompt}\n\nUser Request: {user_request}"

            logger.info(f"🤖 Sending request to Gemini: {user_request}")
            convo = self.model.start_chat()
            response = convo.send_message(
                prompt,
                generation_config=genai.types.GenerationConfig(
                    temperature=self.config.temperature,
                    max_output_tokens=self.config.max_tokens,
                )
            )
            response_text = response.text.strip()

            # Clean up markdown formatting
            if response_text.startswith("```json"):
                response_text = response_text.replace("```json", "").replace("```", "").strip()
            elif response_text.startswith("```"):
                response_text = response_text.replace("```", "").strip()

            # Parse JSON response
            action_plan = json.loads(response_text)

            if "tool_calls" not in action_plan:
                raise ValueError("Response must contain 'tool_calls' array")

            logger.info(f"✅ Generated {len(action_plan['tool_calls'])} tool calls")
            return action_plan

        except json.JSONDecodeError as e:
            logger.error(f"❌ JSON parsing error: {e}")
            logger.error(f"❌ Raw response: {response_text}")
            return {"tool_calls": []}

        except Exception as e:
            logger.error(f"❌ Gemini API error: {e}")
            return {"tool_calls": []}

class PlaywrightMCPOrchestrator:
    def __init__(self, gemini_config=None, mcp_config=None):
        self.gemini_config = gemini_config or GeminiConfig()
        self.mcp_config = mcp_config or MCPConfig()
        self.planner = GeminiActionPlanner(self.gemini_config)

    async def process_natural_language_request(self, user_request: str) -> Dict[str, Any]:
        async with MCPClient(self.mcp_config) as client:
            try:
                # Generate action plan
                action_plan = await self.planner.generate_action_plan(user_request)

                if not action_plan.get("tool_calls"):
                    return {"error": "Failed to generate action plan"}

                # Execute tool calls
                results = []
                for i, tool_call in enumerate(action_plan["tool_calls"], 1):
                    try:
                        logger.info(f"🎬 Executing tool {i}/{len(action_plan['tool_calls'])}: {tool_call['name']}")
                        
                        result = await client.call_tool(
                            tool_call["name"], 
                            tool_call.get("arguments", {})
                        )
                        
                        results.append({
                            "status": "completed",
                            "tool_call": tool_call,
                            "result": result
                        })
                        
                        logger.info(f"✅ Tool {i} completed: {tool_call['name']}")
                        
                        # Small delay between actions
                        if i < len(action_plan["tool_calls"]):
                            await asyncio.sleep(0.5)
                            
                    except Exception as e:
                        results.append({
                            "status": "failed",
                            "tool_call": tool_call,
                            "error": str(e)
                        })
                        logger.error(f"❌ Tool {i} failed: {tool_call['name']} - {e}")

                # Get current page info
                try:
                    page_info_result = await client.call_tool("get_page_info")
                    page_info = json.loads(page_info_result["content"][0]["text"]) if page_info_result.get("content") else {}
                except:
                    page_info = {}

                return {
                    "success": True,
                    "user_request": user_request,
                    "action_plan": action_plan,
                    "execution_results": results,
                    "page_info": page_info,
                    "summary": self._generate_summary(results)
                }

            except Exception as e:
                logger.error(f"❌ MCP orchestration error: {e}")
                return {"error": str(e)}

    def _generate_summary(self, results: List[Dict[str, Any]]) -> str:
        if not results:
            return "❌ No actions executed"
        
        completed = sum(1 for r in results if r.get("status") == "completed")
        total = len(results)
        
        if completed == total:
            return f"✅ All {total} actions completed successfully"
        elif completed > 0:
            return f"⚠️ {completed}/{total} actions completed successfully"
        else:
            return f"❌ All {total} actions failed"

class InteractiveCLI:
    def __init__(self):
        self.orchestrator = PlaywrightMCPOrchestrator()

    async def start(self):
        print("🚀 Gemini + MCP Automation (True MCP Integration)")
        print("💡 Natural language browser automation with MCP protocol")
        print("🎯 Type commands like 'go to google.com' or 'search google for cats'")
        print("📝 Type 'help' for examples or 'exit' to quit\n")
        
        while True:
            try:
                user_input = input("🤖 > ").strip()
                
                if not user_input:
                    continue
                    
                if user_input.lower() in ["exit", "quit", "q"]:
                    print("👋 Goodbye!")
                    break
                    
                if user_input.lower() in ["help", "h"]:
                    self._show_help()
                    continue
                
                print("⚡ Processing...")
                start_time = time.time()
                
                result = await self.orchestrator.process_natural_language_request(user_input)
                
                execution_time = time.time() - start_time
                
                if "error" in result:
                    print(f"❌ Error: {result['error']}")
                else:
                    print(f"{result['summary']} (took {execution_time:.1f}s)")
                    
                    # Show tool calls executed
                    print("📋 Executed tool calls:")
                    for i, tool_call in enumerate(result["action_plan"]["tool_calls"], 1):
                        status = "✅" if i <= len([r for r in result["execution_results"] if r.get("status") == "completed"]) else "❌"
                        print(f"  {status} {i}. {tool_call['name']} - {tool_call.get('arguments', {})}")
                    
                    # Show current page info if available
                    if result.get("page_info") and result["page_info"].get("success"):
                        page_info = result["page_info"]
                        print(f"🌐 Current page: {page_info.get('title', 'Unknown')} ({page_info.get('url', 'Unknown')})")
                
                print()  # Empty line for readability
                
            except KeyboardInterrupt:
                print("\n👋 Goodbye!")
                break
            except Exception as e:
                print(f"❌ Unexpected error: {e}")
                print()

    def _show_help(self):
        print("💡 Example Commands:")
        print("🌐 Navigation:")
        print("  • go to google.com")
        print("  • navigate to youtube.com")
        print("  • open https://github.com")
        print()
        print("🔍 Search:")
        print("  • search google for python tutorials")
        print("  • search for latest news")
        print()
        print("🎮 Interaction:")
        print("  • click the sign in button")
        print("  • type hello world in the search box")
        print("  • scroll down")
        print("  • take a screenshot")
        print()
        print("ℹ️ System:")
        print("  • help - show this help")
        print("  • exit - quit the program")
        print()

# Entry Point
async def main():
    import sys
    
    if len(sys.argv) > 1:
        cmd = sys.argv[1].lower()
        
        if cmd == "test":
            print("🧪 Running MCP test...")
            orchestrator = PlaywrightMCPOrchestrator()
            result = await orchestrator.process_natural_language_request("go to google.com")
            print(json.dumps(result, indent=2, default=str))
            
        else:
            print("Usage: python mcp_client.py [test]")
            print("Or run without arguments for interactive mode")
    else:
        # Interactive CLI mode
        cli = InteractiveCLI()
        await cli.start()

if __name__ == "__main__":
    asyncio.run(main())
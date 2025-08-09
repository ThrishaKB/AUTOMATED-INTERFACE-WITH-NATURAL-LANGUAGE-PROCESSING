// mcp_server.js - Updated with static file serving for screenshots
import express from 'express';
import { McpServer } from '@modelcontextprotocol/sdk/server/mcp.js';
import { StreamableHTTPServerTransport } from '@modelcontextprotocol/sdk/server/streamableHttp.js';
import { z } from 'zod';
import cors from 'cors';
import playwright from 'playwright';
import { randomUUID } from 'node:crypto';
import path from 'path';
import { fileURLToPath } from 'url';

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);

const app = express();

// CORS and JSON middleware at the top
app.use(cors({
    origin: '*',
    methods: ['GET', 'POST', 'DELETE', 'OPTIONS'],
    allowedHeaders: ['Content-Type', 'mcp-session-id'],
    credentials: true,
}));
app.use(express.json());

// ✨ UPDATED: Serve static files from both 'public' directory AND project root (for screenshots)
app.use(express.static(path.join(__dirname, 'public')));
app.use(express.static(__dirname)); // Serve files from project root where screenshots are saved

// ✨ NEW: Specific route for screenshots with proper headers
app.use('/screenshots', express.static(__dirname, {
    setHeaders: (res, filePath) => {
        if (filePath.endsWith('.png') || filePath.endsWith('.jpg') || filePath.endsWith('.jpeg')) {
            res.setHeader('Content-Type', 'image/png');
            res.setHeader('Cache-Control', 'no-cache, no-store, must-revalidate');
            res.setHeader('Pragma', 'no-cache');
            res.setHeader('Expires', '0');
        }
    }
}));

// ✨ NEW: Debug endpoint to list available screenshots
app.get('/api/screenshots', (req, res) => {
    const fs = require('fs');
    try {
        const files = fs.readdirSync(__dirname)
            .filter(file => file.startsWith('screenshot-') && file.endsWith('.png'))
            .map(file => ({
                filename: file,
                url: `http://localhost:3333/${file}`,
                created: fs.statSync(path.join(__dirname, file)).birthtime
            }))
            .sort((a, b) => b.created - a.created);

        res.json({ screenshots: files });
    } catch (error) {
        res.status(500).json({ error: 'Could not list screenshots', details: error.message });
    }
});

// Global browser and page instances
let browser = null;
let page = null;

// Initialize browser with error recovery
async function initBrowser() {
    try {
        // Check if current browser/page is still valid
        if (browser && page && !page.isClosed()) {
            try {
                // Attempt a simple operation to check if the page is responsive
                await page.evaluate(() => document.title);
                console.log('Browser and page are still active.');
                return; // Browser is still working
            } catch (e) {
                console.log('🔄 Browser instance stale or non-responsive, reinitializing...', e.message);
                await closeBrowser();
            }
        }

        console.log('🚀 Initializing browser...');
        browser = await playwright.chromium.launch({
            headless: process.env.HEADLESS === "true" || false,
            slowMo: parseInt(process.env.SLOW_MO) || 300,
            args: ['--no-sandbox', '--disable-setuid-sandbox']
        });

        const context = await browser.newContext({
            viewport: { width: 1280, height: 720 }
        });

        page = await context.newPage();

        // Set reasonable timeouts
        page.setDefaultTimeout(15000);
        page.setDefaultNavigationTimeout(30000);

        console.log("✅ Browser initialized and ready!");
    } catch (error) {
        console.error('❌ Failed to initialize browser:', error);
        throw error;
    }
}

// Cleanup browser with better error handling
async function closeBrowser() {
    try {
        if (page) {
            await page.close();
            page = null;
        }
        if (browser) {
            await browser.close();
            browser = null;
        }
        console.log('🛑 Browser closed');
    } catch (error) {
        console.error('❌ Error closing browser:', error);
        // Force set to null in case of error to ensure fresh start
        browser = null;
        page = null;
    }
}

// Create MCP Server instance
const mcpServer = new McpServer({
    name: 'Natural Language Web Testing Assistant',
    version: '1.0.0'
});

// Register the web automation tool with enhanced actions
mcpServer.registerTool(
    'web_automation',
    {
        title: 'Web Automation Tool',
        description: 'Execute browser actions using Playwright',
        inputSchema: {
            actions: z.array(
                z.object({
                    action: z.string(),
                    selector: z.string().nullable().optional(),
                    text: z.string().nullable().optional(),
                    url: z.string().nullable().optional(),
                    key: z.string().nullable().optional(),
                    direction: z.enum(['up', 'down']).nullable().optional(),
                    amount: z.number().nullable().optional(),
                    timeout: z.number().nullable().optional()
                })
            )
        }
    },
    async ({ actions }) => {
        try {
            // Ensure browser is initialized with retry logic
            let retries = 3;
            while (retries > 0) {
                try {
                    await initBrowser();
                    break;
                } catch (initError) {
                    retries--;
                    console.log(`⚠️ Browser init failed, ${retries} retries left...`);
                    if (retries === 0) throw initError;
                    await new Promise(resolve => setTimeout(resolve, 2000));
                }
            }

            let results = [];

            for (const actionData of actions) {
                const { action, selector, text, url, key, direction, amount, timeout } = actionData;

                console.log(`🎬 Executing action: ${action}`, actionData);

                // Add a check to ensure 'page' is available before proceeding with actions
                if (!page || page.isClosed()) {
                    throw new Error('Playwright page is not initialized or has become invalid during action execution.');
                }

                switch (action) {
                    case 'navigate_to_page':
                        if (!url) throw new Error('URL is required for navigate_to_page action.');
                        console.log(`🌐 Navigating to: ${url}`);
                        await page.goto(url, { waitUntil: "domcontentloaded" });
                        // Auto-handle common cookie consents
                        try {
                            const acceptButton = page.locator('button:has-text("Accept all"), button:has-text("Accept Cookies"), a:has-text("Accept")').first();
                            if (await acceptButton.isVisible({ timeout: 1000 })) {
                                await acceptButton.click();
                                console.log("🍪 Cookie consent accepted (if present)");
                            }
                        } catch (e) {
                            console.log("No common cookie consent button found or clicked within timeout.");
                        }
                        break;

                    case 'click_element':
                        if (!selector) throw new Error('Selector is required for click_element action.');
                        console.log(`👆 Clicking element: ${selector}`);
                        try {
                            await page.waitForSelector(selector, { timeout: 8000 });
                            await page.click(selector);
                        } catch (selectorError) {
                            if (selector.includes("submit") || selector.includes("Search") || selector.includes("login")) {
                                console.log("🔄 Trying alternative methods for form submission...");
                                try {
                                    await page.keyboard.press('Enter');
                                    console.log("✅ Used Enter key instead of button click");
                                } catch (enterError) {
                                    throw selectorError;
                                }
                            } else {
                                throw selectorError;
                            }
                        }
                        break;

                    case 'type_text':
                        if (!selector || text === undefined || text === null) throw new Error('Selector and text are required for type_text action.');
                        console.log(`⌨️ Typing text: "${text}" into ${selector}`);
                        await page.waitForSelector(selector, { timeout: 10000 });
                        await page.fill(selector, text);
                        break;

                    case 'take_screenshot':
                        console.log(`📸 Taking screenshot`);
                        const screenshotPath = `screenshot-${Date.now()}.png`;
                        const fullPath = path.join(__dirname, screenshotPath);
                        await page.screenshot({ path: fullPath, fullPage: true });

                        // ✨ NEW: Log screenshot info and verify file creation
                        console.log(`✅ Screenshot saved: ${fullPath}`);
                        console.log(`🌐 Screenshot URL: http://localhost:3333/${screenshotPath}`);

                        results.push({
                            action: 'take_screenshot',
                            screenshotPath: screenshotPath,
                            fullPath: fullPath,
                            url: `http://localhost:3333/${screenshotPath}`
                        });
                        break;

                    case 'scroll_page':
                        console.log(`📜 Scrolling page ${direction || 'down'}`);
                        const scrollAmount = amount || 500;
                        if (direction === 'up') {
                            await page.mouse.wheel(0, -scrollAmount);
                        } else {
                            await page.mouse.wheel(0, scrollAmount);
                        }
                        break;

                    case 'wait_for_element':
                        if (!selector) throw new Error('Selector is required for wait_for_element action.');
                        console.log(`⏳ Waiting for element: ${selector}`);
                        await page.waitForSelector(selector, {
                            timeout: timeout || 5000
                        });
                        break;

                    case 'get_text':
                        if (!selector) throw new Error('Selector is required for get_text action.');
                        console.log(`📖 Getting text from: ${selector}`);
                        await page.waitForSelector(selector, { timeout: 10000 });
                        const extractedText = await page.textContent(selector);
                        console.log(`Extracted text: "${extractedText}"`);
                        results.push({ action: 'get_text', text: extractedText, selector });
                        break;

                    case 'press_key':
                        if (!key) throw new Error('Key is required for press_key action.');
                        console.log(`⌨️ Pressing key: ${key}`);
                        await page.keyboard.press(key);
                        break;

                    case 'wait_and_click':
                        if (!selector) throw new Error('Selector is required for wait_and_click action.');
                        console.log(`⏳👆 Waiting for and clicking: ${selector}`);
                        await page.waitForSelector(selector, {
                            timeout: timeout || 5000
                        });
                        await page.click(selector);
                        break;

                    case 'verify_login_success':
                        console.log(`✅ Verifying login success`);
                        try {
                            await page.waitForSelector('a:has-text("Logout"), button:has-text("Logout"), .user-menu, #logout', { timeout: 5000 });
                            results.push({ action: 'verify_login_success', success: true });
                        } catch (e) {
                            results.push({ action: 'verify_login_success', success: false, error: 'No logout element found' });
                        }
                        break;

                    case 'verify_element_exists':
                        if (!selector) throw new Error('Selector is required for verify_element_exists action.');
                        console.log(`🔍 Verifying element exists: ${selector}`);
                        try {
                            await page.waitForSelector(selector, { timeout: timeout || 3000 });
                            results.push({ action: 'verify_element_exists', selector, exists: true });
                        } catch (e) {
                            results.push({ action: 'verify_element_exists', selector, exists: false });
                        }
                        break;

                    case 'verify_text_contains':
                        if (!selector || !text) throw new Error('Selector and text are required for verify_text_contains action.');
                        console.log(`🔍 Verifying text contains: "${text}" in ${selector}`);
                        try {
                            await page.waitForSelector(selector, { timeout: 5000 });
                            const elementText = await page.textContent(selector);
                            const contains = elementText.toLowerCase().includes(text.toLowerCase());
                            results.push({ action: 'verify_text_contains', selector, text, contains, actualText: elementText });
                        } catch (e) {
                            results.push({ action: 'verify_text_contains', selector, text, contains: false, error: e.message });
                        }
                        break;

                    default:
                        console.log(`❓ Unknown action: ${action}`);
                        throw new Error(`Unknown action: ${action}`);
                }

                if (!['take_screenshot', 'get_text', 'verify_login_success', 'verify_element_exists', 'verify_text_contains'].includes(action)) {
                    await new Promise(resolve => setTimeout(resolve, 500));
                }
            }

            let currentUrl = 'N/A';
            let currentTitle = 'N/A';
            if (page && !page.isClosed()) {
                try {
                    await page.waitForLoadState('domcontentloaded', { timeout: 5000 }).catch(() => { });
                    currentUrl = page.url();
                    currentTitle = await page.title();
                } catch (e) {
                    console.warn(`Could not get current page info: ${e.message}`);
                }
            }

            return {
                content: [{
                    type: 'text',
                    text: JSON.stringify({
                        success: true,
                        message: 'All actions completed successfully.',
                        currentUrl: currentUrl,
                        currentTitle: currentTitle,
                        results: results
                    }, null, 2)
                }]
            };
        } catch (error) {
            console.error('❌ Error executing action(s):', error);
            return {
                content: [{
                    type: 'text',
                    text: JSON.stringify({
                        success: false,
                        message: 'Action failed: ' + error.message,
                        errorDetails: error.stack
                    }, null, 2)
                }],
                isError: true
            };
        }
    }
);

const transports = {};

app.post('/mcp', async (req, res) => {
    try {
        const sessionId = req.headers['mcp-session-id'];
        let transport;

        if (!sessionId && req.body.method === 'initialize') {
            transport = new StreamableHTTPServerTransport({
                sessionIdGenerator: () => randomUUID(),
                onsessioninitialized: (newSessionId) => {
                    transports[newSessionId] = transport;
                    console.log(`MCP session initialized: ${newSessionId}`);
                }
            });
            transport.onclose = () => {
                if (transport.sessionId) {
                    console.log(`MCP session ${transport.sessionId} closed.`);
                    delete transports[transport.sessionId];
                }
            };
            await mcpServer.connect(transport);
        } else if (sessionId && transports[sessionId]) {
            transport = transports[sessionId];
        } else {
            res.status(400).json({
                jsonrpc: '2.0',
                error: {
                    code: -32000,
                    message: 'Bad Request: No valid session ID provided or invalid initialization request.',
                },
                id: null,
            });
            return;
        }

        // For debugging, log the incoming request body
        console.log('Incoming MCP request body:', JSON.stringify(req.body, null, 2));

        await transport.handleRequest(req, res, req.body);
    } catch (error) {
        console.error('Error handling MCP request:', error);
        if (!res.headersSent) {
            res.status(500).json({
                jsonrpc: '2.0',
                error: {
                    code: -32603,
                    message: 'Internal server error',
                },
                id: null,
            });
        }
    }
});

const handleSessionRequest = async (req, res) => {
    const sessionId = req.headers['mcp-session-id'];
    if (!sessionId || !transports[sessionId]) {
        res.status(400).send('Invalid or missing session ID');
        return;
    }
    const transport = transports[sessionId];
    await transport.handleRequest(req, res);
};

app.get('/mcp', handleSessionRequest);
app.delete('/mcp', handleSessionRequest);

app.get('/health', (req, res) => {
    res.json({ status: 'MCP Server running 🚀' });
});

app.get('/page-info', async (req, res) => {
    try {
        if (!browser || !page || page.isClosed()) {
            console.warn('Attempted to get page info but browser/page is not active or closed. Re-initializing...');
            try {
                await initBrowser();
            } catch (initError) {
                return res.status(500).json({ error: 'Browser not ready and failed to re-initialize for page info.', details: initError.message });
            }
        }

        if (!page) {
            return res.status(200).json({ error: 'No active page in browser instance after re-initialization attempt.' });
        }

        await page.waitForLoadState('domcontentloaded', { timeout: 5000 }).catch(() => { });

        const info = {
            url: page.url(),
            title: await page.title(),
            timestamp: new Date().toISOString()
        };

        res.json(info);
    } catch (error) {
        console.error('❌ Error fetching page info:', error);
        res.status(500).json({ error: error.message, details: error.stack });
    }
});

app.get('/', (req, res) => {
    res.send(`
        <html>
            <head>
                <title>StyleShop Demo</title>
                <style>
                    body { font-family: Arial, sans-serif; max-width: 800px; margin: 50px auto; padding: 20px; }
                    .demo-link { display: block; margin: 20px 0; padding: 15px; background: #f0f0f0; border-radius: 8px; text-decoration: none; color: #333; }
                    .demo-link:hover { background: #e0e0e0; }
                </style>
            </head>
            <body>
                <h1>🛍️ StyleShop Demo</h1>
                <p>Welcome to the StyleShop automation testing demo!</p>

                <h2>🎯 Test Pages:</h2>
                <a href="/login.html" class="demo-link">
                    <strong>🔐 Login Page</strong><br>
                    Test login functionality with valid/invalid credentials
                </a>
                <a href="/shop.html" class="demo-link">
                    <strong>🛒 Shopping Page</strong><br>
                    Browse products, search, and add items to cart
                </a>
                <a href="/cart.html" class="demo-link">
                    <strong>🛍️ Shopping Cart</strong><br>
                    View cart, modify quantities, and checkout
                </a>

                <h2>🤖 Test Commands to Try:</h2>
                <div style="background: #f8f9fa; padding: 20px; border-radius: 8px; border-left: 4px solid #28a745;">
                    <p><strong>Login Testing:</strong></p>
                    <code>go to localhost:3333/login.html and test login with wrong password</code><br><br>
                    <code>login with admin@styleshop.com and admin123</code><br><br>

                    <p><strong>Shopping Flow:</strong></p>
                    <code>search for dresses and add first item to cart</code><br><br>
                    <code>navigate to accessories category and take screenshot</code><br><br>

                    <p><strong>Complete Journey:</strong></p>
                    <code>login successfully, search for red dress, add to cart, and go to checkout</code>
                </div>

                <h2>📊 Server Status:</h2>
                <p>✅ MCP Server: Running on port 3333</p>
                <p>✅ Static Files: Serving demo pages & screenshots</p>
                <p>✅ Browser Automation: Ready</p>
                
                <h2>📸 Screenshots:</h2>
                <p><a href="/api/screenshots">View all captured screenshots</a></p>
            </body>
        </html>
    `);
});

const PORT = 3333;
app.listen(PORT, () => {
    console.log(`✅ MCP HTTP Server running on http://localhost:${PORT}`);
    console.log(`✅ Health check available at http://localhost:${PORT}/health`);
    console.log(`📄 Page info available at http://localhost:${PORT}/page-info`);
    console.log(`📸 Screenshots API at http://localhost:${PORT}/api/screenshots`);
    console.log(`🏠 Demo home page at http://localhost:${PORT}`);
    console.log(`🔐 Login demo at http://localhost:${PORT}/login.html`);
    console.log(`🛒 Shop demo at http://localhost:${PORT}/shop.html`);
    console.log(`🛍️ Cart demo at http://localhost:${PORT}/cart.html`);
    console.log(`\n🎯 Ready for natural language automation testing!`);
    console.log(`📁 Serving static files from: ${__dirname}`);
});

process.on('SIGTERM', async () => {
    console.log('🛑 MCP Server shutting down (SIGTERM)...');
    await closeBrowser();
    process.exit(0);
});

process.on('SIGINT', async () => {
    console.log('🛑 MCP Server shutting down (SIGINT)...');
    await closeBrowser();
    process.exit(0);
});
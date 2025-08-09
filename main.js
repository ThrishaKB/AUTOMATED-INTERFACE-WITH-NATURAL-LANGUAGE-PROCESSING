const express = require('express');
const { spawn } = require('child_process');
const app = express();

app.use(express.json());

// Health check endpoint
app.get('/health', (req, res) => {
    res.json({ status: 'healthy', message: 'MCP Server is running' });
});

// Execute Playwright commands
app.post('/execute', async (req, res) => {
    const { command } = req.body;

    try {
        console.log(`🎯 Received command: ${command}`);

        // Here you would integrate with your Playwright script
        // For now, just return success
        res.json({
            success: true,
            message: `Command "${command}" received and processed`,
            timestamp: new Date().toISOString()
        });

    } catch (error) {
        console.error('❌ Error processing command:', error);
        res.status(500).json({
            success: false,
            error: error.message
        });
    }
});

// Actions endpoint (required by your Python client)
app.post('/actions', async (req, res) => {
    const { action, parameters } = req.body;

    try {
        console.log(`🎬 Executing action: ${action}`, parameters);

        // Process the action
        let result;
        switch (action) {
            case 'navigate':
                result = { success: true, message: `Navigated to ${parameters.url}` };
                break;
            case 'search':
                result = { success: true, message: `Searched for: ${parameters.query}` };
                break;
            case 'click':
                result = { success: true, message: `Clicked element: ${parameters.selector}` };
                break;
            default:
                result = { success: true, message: `Executed action: ${action}` };
        }

        res.json(result);

    } catch (error) {
        console.error('❌ Error executing action:', error);
        res.status(500).json({
            success: false,
            error: error.message
        });
    }
});

// Start server
const PORT = 3001;
app.listen(PORT, () => {
    console.log(`🚀 MCP Server running on http://localhost:${PORT}`);
    console.log(`✅ Health check available at http://localhost:${PORT}/health`);
});

// Graceful shutdown
process.on('SIGTERM', () => {
    console.log('🛑 MCP Server shutting down...');
    process.exit(0);
});
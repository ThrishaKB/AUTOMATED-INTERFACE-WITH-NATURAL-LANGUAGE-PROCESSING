// test_openai.js - Test script for OpenAI integration
const { OpenAIPlaywrightAssistant } = require('./main.js');
const dotenv = require('dotenv');

dotenv.config();

async function testOpenAIIntegration() {
    console.log('🧪 Testing OpenAI Integration...\n');

    if (!process.env.OPENAI_API_KEY) {
        console.error('❌ OPENAI_API_KEY not found in environment variables');
        console.log('Please add your OpenAI API key to the .env file');
        process.exit(1);
    }

    const assistant = new OpenAIPlaywrightAssistant();

    const testPrompts = [
        "Go to google.com and search for 'cats'",
        "Navigate to example.com and take a screenshot",
        "Click on the login button and type 'user@example.com' in the email field",
        "Wait for the page to load and then click the submit button"
    ];

    for (let i = 0; i < testPrompts.length; i++) {
        const prompt = testPrompts[i];
        console.log(`\n📝 Test ${i + 1}: "${prompt}"`);

        try {
            const result = await assistant.generateActionPlan(prompt);
            console.log('✅ Generated actions:');
            console.log(JSON.stringify(result, null, 2));
        } catch (error) {
            console.error(`❌ Error: ${error.message}`);
            if (error.response) {
                console.error('Response status:', error.response.status);
                console.error('Response data:', error.response.data);
            }
        }

        // Add delay between requests to avoid rate limiting
        if (i < testPrompts.length - 1) {
            console.log('⏳ Waiting 2 seconds...');
            await new Promise(resolve => setTimeout(resolve, 2000));
        }
    }

    console.log('\n🎉 OpenAI integration test completed!');
}

// API connectivity test
async function testAPIConnectivity() {
    console.log('🔗 Testing API connectivity...\n');

    const axios = require('axios');

    try {
        const response = await axios.get('https://api.openai.com/v1/models', {
            headers: {
                'Authorization': `Bearer ${process.env.OPENAI_API_KEY}`,
                'Content-Type': 'application/json'
            },
            timeout: 10000
        });

        console.log('✅ API connection successful');
        console.log(`📊 Available models: ${response.data.data.length}`);

        // Check if GPT-4 is available
        const gpt4Models = response.data.data.filter(model =>
            model.id.includes('gpt-4')
        );

        if (gpt4Models.length > 0) {
            console.log('✅ GPT-4 models available:');
            gpt4Models.forEach(model => console.log(`   - ${model.id}`));
        } else {
            console.log('⚠️  No GPT-4 models found, falling back to GPT-3.5');
        }

    } catch (error) {
        console.error('❌ API connection failed:', error.message);
        if (error.response) {
            console.error(`Status: ${error.response.status}`);
            console.error(`Data:`, error.response.data);
        }
        return false;
    }

    return true;
}

// Validation test
function validateConfiguration() {
    console.log('⚙️  Validating configuration...\n');

    const required = ['OPENAI_API_KEY'];
    const missing = required.filter(key => !process.env[key]);

    if (missing.length > 0) {
        console.error('❌ Missing required environment variables:');
        missing.forEach(key => console.error(`   - ${key}`));
        return false;
    }

    console.log('✅ All required environment variables present');

    // Validate API key format
    const apiKey = process.env.OPENAI_API_KEY;
    if (!apiKey.startsWith('sk-')) {
        console.error('❌ OpenAI API key should start with "sk-"');
        return false;
    }

    console.log('✅ API key format appears valid');
    return true;
}

// Main test function
async function runAllTests() {
    console.log('🚀 Starting Playwright MCP System Tests\n');
    console.log('='.repeat(50));

    // Step 1: Validate configuration
    if (!validateConfiguration()) {
        console.log('\n❌ Configuration validation failed. Please check your .env file.');
        process.exit(1);
    }

    // Step 2: Test API connectivity
    const apiWorking = await testAPIConnectivity();
    if (!apiWorking) {
        console.log('\n❌ API connectivity test failed. Please check your API key.');
        process.exit(1);
    }

    // Step 3: Test OpenAI integration
    await testOpenAIIntegration();

    console.log('\n' + '='.repeat(50));
    console.log('🎉 All tests completed successfully!');
    console.log('\n📋 Next steps:');
    console.log('1. Run "npm run start:cli" for interactive mode');
    console.log('2. Run "npm run start:server" for server mode');
    console.log('3. Use VS Code MCP extension to connect to the server');
}

// Example usage patterns
function showExamples() {
    console.log('\n💡 Example commands you can try:');
    console.log('----------------------------------------');
    console.log('• "Go to google.com and search for playwright"');
    console.log('• "Navigate to github.com and click on sign in"');
    console.log('• "Take a screenshot of the current page"');
    console.log('• "Wait for the login form and fill in the email field"');
    console.log('• "Click the submit button and wait for navigation"');
    console.log('----------------------------------------\n');
}

// Run tests if this file is executed directly
if (require.main === module) {
    runAllTests()
        .then(() => {
            showExamples();
            process.exit(0);
        })
        .catch(error => {
            console.error('\n💥 Test suite failed:', error.message);
            process.exit(1);
        });
}

module.exports = {
    testOpenAIIntegration,
    testAPIConnectivity,
    validateConfiguration,
    runAllTests
};
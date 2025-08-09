// quick-fix.js - Simple fix for browser issues
const { chromium } = require('playwright');

async function quickTest() {
    console.log('🔧 Quick Browser Test & Fix');
    console.log('═══════════════════════════');

    let browser = null;
    let page = null;

    try {
        console.log('1️⃣ Testing browser launch...');
        browser = await chromium.launch({
            headless: false,
            slowMo: 100
        });
        console.log('✅ Browser launched successfully');

        console.log('2️⃣ Creating new page...');
        page = await browser.newPage();
        console.log('✅ Page created successfully');

        console.log('3️⃣ Testing navigation...');
        await page.goto('https://www.google.com', {
            waitUntil: 'networkidle',
            timeout: 30000
        });
        console.log('✅ Navigation successful');

        console.log('4️⃣ Getting page title...');
        const title = await page.title();
        console.log(`✅ Page title: "${title}"`);

        console.log('5️⃣ Taking screenshot...');
        await page.screenshot({ path: 'test-screenshot.png' });
        console.log('✅ Screenshot saved as test-screenshot.png');

        console.log('\n🎉 All tests passed! Your setup is working correctly.');
        console.log('📋 You can now run: node main.js');

    } catch (error) {
        console.error('\n❌ Test failed:', error.message);
        console.log('\n🔧 Troubleshooting steps:');

        if (error.message.includes('Browser has been closed')) {
            console.log('• Browser closed unexpectedly - try restarting');
        }
        if (error.message.includes('Executable doesn\'t exist')) {
            console.log('• Run: npx playwright install');
        }
        if (error.message.includes('timeout')) {
            console.log('• Check your internet connection');
            console.log('• Try running with headless: true');
        }
        if (error.message.includes('Target page')) {
            console.log('• Close any other browser instances');
            console.log('• Restart your terminal/command prompt');
        }

        console.log('\n💡 Common fixes:');
        console.log('1. npm install playwright');
        console.log('2. npx playwright install');
        console.log('3. Close all browser windows');
        console.log('4. Restart your terminal');

    } finally {
        if (page) {
            try {
                await page.close();
            } catch (e) {
                // Ignore close errors
            }
        }
        if (browser) {
            try {
                await browser.close();
            } catch (e) {
                // Ignore close errors
            }
        }
        console.log('\n🧹 Cleanup completed');
    }
}

// Simple automation test
async function automationTest() {
    console.log('\n🤖 Testing Basic Automation...');

    const { FreePlaywrightAutomation } = require('./main.js');
    const automation = new FreePlaywrightAutomation();

    try {
        await automation.initialize();

        console.log('Testing commands:');

        // Test navigation
        console.log('\n📍 Testing navigation...');
        let result = await automation.processCommand('go to google');
        console.log('Result:', result.success ? '✅' : '❌', result.action || result.error);

        // Test screenshot
        console.log('\n📸 Testing screenshot...');
        result = await automation.processCommand('take screenshot');
        console.log('Result:', result.success ? '✅' : '❌', result.action || result.error);

        console.log('\n🎉 Automation test completed!');

    } catch (error) {
        console.error('❌ Automation test failed:', error.message);
    } finally {
        await automation.cleanup();
    }
}

async function main() {
    const arg = process.argv[2];

    if (arg === 'auto') {
        await automationTest();
    } else {
        await quickTest();
    }
}

if (require.main === module) {
    main();
}
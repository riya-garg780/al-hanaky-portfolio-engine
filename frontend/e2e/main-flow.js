// Browser test of the main flow: Dashboard -> Clients -> Reports -> Excel -> Comparison & benchmark. Uses SYNTHETIC fixtures.
// Usage: node e2e/main-flow.js <screenshot-dir>   (BASE_URL, ADMIN_EMAIL, ADMIN_PASSWORD may be set)
const { chromium } = require('playwright');
const path = require('path');
const BASE = process.env.BASE_URL || 'http://localhost:3000';
const FIX = path.resolve(__dirname, '../../backend/fixtures/synthetic');
const OUT = process.argv[2] || '.';
const CLIENT = `E2E Client ${Date.now() % 100000} (SYNTHETIC)`;
const step = (m) => console.log('•', m);
(async () => {
  const b = await chromium.launch();
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 }, acceptDownloads: true });
  const p = await ctx.newPage();
  const errs = [];
  p.on('pageerror', (e) => errs.push(e.message));
  p.on('dialog', (d) => d.accept());
  await p.goto(`${BASE}/login`);
  await p.fill('input[type=email]', process.env.ADMIN_EMAIL || 'admin@synthetic.example');
  await p.fill('input[type=password]', process.env.ADMIN_PASSWORD || 'Admin-Dev-Pass-2026');
  await p.click('button[type=submit]');
  await p.waitForSelector('text=Queries raised');
  step('dashboard after login: ' + (await p.locator('main .grid').first().innerText()).replace(/\n+/g, ' | '));
  await p.screenshot({ path: `${OUT}/1-dashboard-empty.png` });

  await p.click('nav >> text=Clients');
  await p.fill('input[placeholder="e.g. Al Hanaky Family Office"]', CLIENT);
  await p.fill('input[placeholder="e.g. 250,000,000"]', '250000000');
  await p.click('button:has-text("Add client")');
  await p.waitForSelector(`text=${CLIENT}`);
  step('client added with AUM: ' + (await p.locator(`tr:has-text("${CLIENT}")`).innerText()).replace(/\t/g, ' | '));
  await p.screenshot({ path: `${OUT}/2-clients.png` });

  await p.click(`tr:has-text("${CLIENT}") >> a`);
  await p.waitForSelector('text=Reports for this client');
  await p.setInputFiles('input[type=file]', ['SYNTHETIC_JPM_Statement_Q3_2026.pdf', 'SYNTHETIC_Citi_Account_Overview_Q3_2026.xlsx',
    'SYNTHETIC_Barclays_Valuation_Q3_2026.csv'].map((f) => path.join(FIX, f)));
  await p.click('button:has-text("Upload 3 file(s)")');
  await p.waitForSelector('text=3 file(s) received');
  step('upload response shown immediately');
  await p.waitForFunction(() => document.querySelectorAll('main table tbody tr').length === 3 &&
    [...document.querySelectorAll('main table tbody tr')].every((tr) => tr.innerText.includes('Ready')), null, { timeout: 120000 });
  step('all 3 reports Ready:\n   ' + (await p.locator('main table').first().innerText()).split('\n').filter((l) => l.includes('SYNTHETIC')).map((l) => l.replace(/\t/g, ' | ')).join('\n   '));
  await p.click('button:has-text("View") >> nth=0');
  await p.waitForSelector('text=Figures read from the report');
  step('report detail: ' + (await p.locator('text=/page \\d/').count()) + ' figures with page references');
  await p.screenshot({ path: `${OUT}/3-reports.png`, fullPage: true });

  await p.click('nav >> text=Excel Automation');
  await p.waitForSelector('text=1. Your Excel file');
  await p.setInputFiles('input[type=file]', path.join(FIX, 'SYNTHETIC_Alpha_Quarterly_Template.xlsx'));
  await p.waitForSelector('text=/Excel file added/');
  step(await p.locator('[role=status]').innerText());
  for (const cb of await p.locator('input[type=checkbox]').all()) await cb.check();
  await p.click('button:has-text("Fill Excel")');
  await p.waitForSelector('text=3. Filled Excel', { timeout: 120000 });
  step((await p.locator('text=/cell\\(s\\) filled/').innerText()));
  const [dl] = await Promise.all([p.waitForEvent('download'), p.click('button:has-text("Download filled Excel")')]);
  await dl.saveAs(`${OUT}/filled.xlsx`);
  step('downloaded ' + dl.suggestedFilename());
  await p.screenshot({ path: `${OUT}/4-excel.png`, fullPage: true });

  await p.click('nav >> text=Portfolio Comparison');
  await p.waitForSelector('text=1. Reports to compare');
  const boxes = p.locator('input[type=checkbox]');
  await boxes.nth(0).check(); await boxes.nth(1).check();
  const sel = p.locator('select').nth(1);
  const val = await sel.locator('option', { hasText: 'S&P 500' }).first().getAttribute('value');
  await sel.selectOption(val);
  await p.click('summary:has-text("Add a benchmark or upload benchmark data")');
  await p.fill('input[placeholder="e.g. Bloomberg export, 1 Dec 2026"]', 'SYNTHETIC test file (not real index data)');
  await p.setInputFiles('details input[type=file]', path.join(FIX, 'SYNTHETIC_benchmark_levels.csv'));
  await p.click('button:has-text("Upload data")');
  await p.waitForSelector('text=Benchmark data saved');
  await p.click('button:text-is("Compare")');
  if (await p.waitForSelector('text=Exchange rate needed', { timeout: 5000 }).catch(() => null)) {
    step('exchange rate requested: ' + (await p.locator('text=/^1 [A-Z]{3} =/').allInnerTexts()).join(', '));
    await p.fill('input[placeholder="e.g. 0.2666"]', '0.2666');
    await p.fill('input[placeholder="e.g. SAMA reference rate 30 Sep 2026"]', 'SYNTHETIC test rate');
    await p.click('button:has-text("Save rate and compare")');
  }
  await p.waitForSelector('text=Side-by-side comparison', { timeout: 60000 }).catch(async (e) => {
    await p.screenshot({ path: `${OUT}/5-compare-error.png`, fullPage: true });
    console.log('screen messages:', await p.locator('[role=status]').allInnerTexts()); throw e; });
  step('benchmark table:\n   ' + (await p.locator('table:has-text("Benchmark return")').innerText()).split('\n').slice(1).map((l) => l.replace(/\t/g, ' | ')).join('\n   '));
  for (const [btn, ext] of [['Download Excel', 'xlsx'], ['Download PDF', 'pdf']]) {
    const [d] = await Promise.all([p.waitForEvent('download'), p.click(`button:has-text("${btn}")`)]);
    await d.saveAs(`${OUT}/comparison.${ext}`); step('downloaded ' + d.suggestedFilename());
  }
  await p.screenshot({ path: `${OUT}/5-compare.png`, fullPage: true });

  await p.click('nav >> text=Dashboard');
  await p.waitForSelector(`text=${CLIENT}`);
  step('dashboard after work: ' + (await p.locator('main .grid').first().innerText()).replace(/\n+/g, ' | '));
  await p.screenshot({ path: `${OUT}/6-dashboard.png`, fullPage: true });
  console.log('PAGE ERRORS', JSON.stringify(errs));
  await b.close();
})().catch((e) => { console.error('FAILED', e.message); process.exit(1); });

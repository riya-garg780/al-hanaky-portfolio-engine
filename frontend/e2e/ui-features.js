/** Clicks through the feature pages not covered by ui-walkthrough.js and reports what each action returned.
 *  Run after ui-walkthrough.js on the same database. Usage: node e2e/ui-features.js [outDir] */
const { chromium } = require('playwright');
const path = require('path'); const fs = require('fs');
const BASE = process.env.WEB_URL || 'http://localhost:3000';
const FIX = path.resolve(__dirname, '../../backend/fixtures/synthetic');
const OUT = process.argv[2] || path.resolve(__dirname, 'shots'); fs.mkdirSync(OUT, { recursive: true });
const PW = process.env.DEMO_PASSWORD || 'Synthetic-Demo-2026';
const results = []; const errors = [];
async function login(b, email, pw = PW) {
  const p = await (await b.newContext({ viewport: { width: 1440, height: 1000 } })).newPage();
  p.on('pageerror', (e) => errors.push(`${p.url()} ${e.message}`));
  await p.goto(`${BASE}/login`); await p.fill('input[type=email]', email); await p.fill('input[type=password]', pw);
  await p.click('button[type=submit]'); await p.waitForURL((u) => !u.pathname.startsWith('/login')); return p;
}
const status = async (p) => (await p.locator('[role=status]').first().innerText({ timeout: 60000 }).catch(() => '(no message)')).trim();
async function section(name, fn) {
  try { const r = await fn(); results.push({ name, ok: true, detail: r }); } catch (e) { results.push({ name, ok: false, detail: String(e.message).slice(0, 300) }); }
}
const field = (p, label) => p.locator(`label:has-text("${label}")`).first().locator('input,select,textarea').first();

(async () => {
  const b = await chromium.launch();
  const A = await login(b, 'analyst@synthetic.example');
  const R = await login(b, 'reviewer@synthetic.example');
  const ADM = await login(b, 'admin@synthetic.example', process.env.ADMIN_PASSWORD || 'Admin-Dev-Pass-2026');

  await section('Benchmarks: recommend → approve → analyse (JPM)', async () => {
    await A.goto(`${BASE}/benchmarks`); await A.waitForTimeout(1500);
    await field(A, 'Portfolio').selectOption({ label: 'JPM Global Balanced' });
    await A.click('button:has-text("Recommend benchmark")'); await A.waitForSelector('button:has-text("Approve this")', { timeout: 30000 });
    await field(A, 'Analyst rationale').fill('Balanced global mandate; composite matches the strategic allocation (SYNTHETIC test)');
    await A.locator('button:has-text("Approve this")').first().click(); const m1 = await status(A);
    await A.waitForTimeout(800);
    await A.click('button:has-text("Analyse vs approved benchmark")'); await A.waitForTimeout(3000);
    await A.screenshot({ path: path.join(OUT, 'f1-benchmark-analysis.png'), fullPage: true });
    const txt = await A.locator('main').innerText();
    return `${m1} | analysis shown: ${/Tracking error/i.test(txt)} | excess shown: ${/Excess/i.test(txt)}`;
  });

  await section('AI Insights: ask (analyst) → approve (reviewer)', async () => {
    await A.goto(`${BASE}/insights`); await A.waitForTimeout(1500);
    for (const n of ['JPM Global Balanced', 'Citi US Growth']) await A.check(`label:has-text("${n}") input[type=checkbox]`);
    await field(A, 'Question').fill('Why did Citi US Growth outperform JPM Global Balanced this quarter?');
    await A.click('button:has-text("Ask")'); await A.waitForSelector('text=Facts', { timeout: 60000 }); await A.waitForTimeout(800);
    await A.screenshot({ path: path.join(OUT, 'f2-insight.png'), fullPage: true });
    await R.goto(`${BASE}/insights`); await R.waitForTimeout(1500);
    await R.locator('main table button, main table a').first().click(); await R.waitForTimeout(800);
    await field(R, 'Review comment').fill('Checked against comparison results').catch(() => {});
    await R.click('button:has-text("Approve for publication")'); return await status(R);
  });

  await section('Excel: upload template → approve mappings → approve template → generate', async () => {
    await A.goto(`${BASE}/excel`); await A.waitForTimeout(1500);
    await field(A, 'Template name').fill('Alpha Quarterly (SYNTHETIC UI)');
    await A.setInputFiles('input[type=file]', path.join(FIX, 'SYNTHETIC_Alpha_Quarterly_Template.xlsx'));
    await A.click('button:has-text("Upload & analyse")'); await A.waitForSelector('text=Workbook structure', { timeout: 60000 }); await A.waitForTimeout(1000);
    const boxes = A.locator('main table input[type=checkbox]'); const n = await boxes.count();
    for (let i = 0; i < n; i++) await boxes.nth(i).check().catch(() => {});
    await A.locator('button:has-text("Approve selected")').click(); await A.waitForTimeout(1500); const m1 = await status(A); await A.waitForTimeout(1000);
    await A.click('button:has-text("Approve template")'); const m2 = await status(A); await A.waitForTimeout(1000);
    await A.locator('label:has-text("Reporting package") select').selectOption({ index: 1 });
    await A.click('button:has-text("Generate workbook")'); const m3 = await A.waitForSelector('text=Workbook generated as a new version', { timeout: 60000 }).then(() => 'Workbook generated').catch(async () => 'NOT generated: ' + (await A.locator('main').innerText()).match(/[^\n]*(frozen|error|must|cannot|not )[^\n]*/i)?.[0]);
    await A.screenshot({ path: path.join(OUT, 'f3-excel.png'), fullPage: true });
    return `${n} mapping checkboxes | ${m1} | ${m2} | ${m3}`;
  });

  await section('Clients: create client (admin)', async () => {
    await ADM.goto(`${BASE}/clients`); await ADM.waitForTimeout(1500);
    await field(ADM, 'Name').fill('UI Test Client (SYNTHETIC)'); await field(ADM, 'Code').fill('UI-TEST');
    await ADM.locator('main button:has-text("Create"), main button:has-text("Save"), main button:has-text("Add")').first().click();
    return await status(ADM);
  });

  await section('Portfolios: create portfolio (admin)', async () => {
    await ADM.goto(`${BASE}/portfolios`); await ADM.waitForTimeout(1500);
    await ADM.locator('label:has-text("Client") select').first().selectOption({ label: 'Synthetic Family Office Alpha (SYNTHETIC)' }); await ADM.waitForTimeout(800);
    await field(ADM, 'Name').fill('UI Test Portfolio'); await field(ADM, 'Account number').fill('UI-0001');
    await ADM.locator('main button:has-text("Create"), main button:has-text("Save"), main button:has-text("Add")').first().click();
    return await status(ADM);
  });

  await section('Read-only: no upload/advance buttons', async () => {
    const O = await login(b, 'readonly@synthetic.example');
    await O.goto(`${BASE}/upload`); await O.waitForTimeout(1200);
    const up = await O.locator('button:has-text("Upload")').count();
    await O.goto(`${BASE}/review?package=1`); await O.waitForTimeout(1500);
    const adv = await O.locator('button:has-text("Advance to")').count();
    return `upload buttons visible: ${up}, advance buttons: ${adv}`;
  });

  for (const r of results) console.log(r.ok ? 'PASS' : 'FAIL', '-', r.name, '::', r.detail);
  console.log('PAGE ERRORS', JSON.stringify(errors));
  await b.close();
})();

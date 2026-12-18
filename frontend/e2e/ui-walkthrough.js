/**
 * Browser walkthrough of the main analyst/reviewer journey on SYNTHETIC data.
 * Requires: API on :8000 (with worker or TASKS_EAGER), web on :3000, a freshly seeded dev database (`python -m app.seed --demo`).
 * Steps marked [UI] are performed by clicking in the browser; steps marked [API] use the logged-in user's own
 * session token for repetitive row-by-row review that a person would do by clicking each row.
 * Usage: node e2e/ui-walkthrough.js [outDir]
 */
const { chromium } = require('playwright');
const path = require('path');
const BASE = process.env.WEB_URL || 'http://localhost:3000';
const FIX = path.resolve(__dirname, '../../backend/fixtures/synthetic');
const OUT = process.argv[2] || path.resolve(__dirname, 'shots');
const PW = process.env.DEMO_PASSWORD || 'Synthetic-Demo-2026';
const fs = require('fs'); fs.mkdirSync(OUT, { recursive: true });
const errors = [];
const step = (m) => console.log('•', m);

async function login(b, email) {
  const ctx = await b.newContext({ viewport: { width: 1440, height: 1000 } });
  const p = await ctx.newPage();
  p.on('pageerror', (e) => errors.push(`${p.url()} PAGEERROR ${e.message}`));
  p.on('console', (m) => { if (m.type() === 'error' && !/the server responded with a status of 4\d\d/.test(m.text())) errors.push(`${p.url()} ${m.text()}`); });
  await p.goto(`${BASE}/login`);
  await p.fill('input[type=email]', email); await p.fill('input[type=password]', PW);
  await p.click('button[type=submit]'); await p.waitForURL((u) => !u.pathname.startsWith('/login'));
  const token = await p.evaluate(() => Object.entries(sessionStorage).find(([k]) => /token/i.test(k))?.[1]);
  const api = async (method, url, body) => {
    const r = await p.request.fetch(`${BASE}/api${url}`, { method, headers: { Authorization: `Bearer ${token}`, ...(body && !body.multipart ? { 'Content-Type': 'application/json' } : {}) },
      ...(body?.multipart ? { multipart: body.multipart } : body ? { data: JSON.stringify(body) } : {}) });
    const txt = await r.text(); if (!r.ok()) throw new Error(`${method} ${url} -> ${r.status()} ${txt.slice(0, 400)}`);
    return txt ? JSON.parse(txt) : null;
  };
  return { p, api };
}
const shot = (p, n) => p.screenshot({ path: path.join(OUT, `${n}.png`), fullPage: true });
const sel = (p, label) => p.locator(`label:has-text("${label}") select`).first();

(async () => {
  const b = await chromium.launch();
  const A = await login(b, 'analyst@synthetic.example');

  step('[UI] create package and upload three bank reports');
  await A.p.goto(`${BASE}/upload`); await A.p.waitForTimeout(800);
  await A.p.click('summary:has-text("Create a new package")');
  await A.p.fill('input[placeholder="e.g. Q3 2026 review"]', 'Q3 2026 (SYNTHETIC UI walkthrough)');
  const dates = A.p.locator('input[type=date]'); await dates.nth(0).fill('2026-07-01'); await dates.nth(1).fill('2026-09-30');
  await A.p.click('button:has-text("Create package")'); await A.p.waitForSelector('text=Reporting package created');
  await A.p.setInputFiles('input[type=file]', ['SYNTHETIC_JPM_Statement_Q3_2026.pdf', 'SYNTHETIC_Citi_Account_Overview_Q3_2026.xlsx', 'SYNTHETIC_Barclays_Valuation_Q3_2026.csv'].map((f) => path.join(FIX, f)));
  await A.p.click('button:has-text("Upload 3 file(s)")'); await A.p.waitForSelector('text=Upload results', { timeout: 60000 });
  await shot(A.p, '01-upload');
  const pkg = (await A.api('GET', '/packages?client_id=1')).find((x) => x.name.includes('UI walkthrough'));
  for (let i = 0; i < 60; i++) {
    const reps = await A.api('GET', `/reports?package_id=${pkg.id}`);
    if (reps.length === 3 && reps.every((r) => !['uploaded', 'processing'].includes(r.status))) { step(`reports: ${reps.map((r) => r.status).join(', ')}`); break; }
    await A.p.waitForTimeout(1000);
  }

  step('[UI] review page: bulk-approve each report');
  await A.p.goto(`${BASE}/review?package=${pkg.id}`); await A.p.waitForTimeout(1500);
  const reps = await A.api('GET', `/reports?package_id=${pkg.id}`);
  for (const r of reps) {
    await A.p.click(`button:has-text("${r.filename}")`); await A.p.waitForTimeout(800);
    await A.p.click('button:has-text("Approve high-confidence mapped values")'); await A.p.waitForSelector('text=Approved values with approved mappings'); await A.p.waitForTimeout(600);
  }
  await shot(A.p, '02-review-after-bulk');
  step('[API] row-by-row decisions on remaining pending values (as the analyst)');
  for (const r of reps) {
    const vals = await A.api('GET', `/reports/${r.id}/values`); const list = Array.isArray(vals) ? vals : vals.values;
    for (const v of list.filter((x) => x.status === 'pending')) {
      const unmapped = ['metric', 'allocation', 'return_series'].includes(v.kind) && !v.metric_code;
      await A.api('PATCH', `/values/${v.id}`, { status: unmapped ? 'rejected' : 'approved' });
    }
  }
  for (const e of await A.api('GET', `/exceptions?package_id=${pkg.id}&status=open`)) {
    if (e.severity === 'critical') throw new Error('unexpected critical exception ' + JSON.stringify(e));
    await A.api('POST', `/exceptions/${e.id}/resolve`, { status: 'accepted', note: 'Reviewed against SYNTHETIC source document' });
  }

  step('[UI] advance workflow to Reconciliation Completed');
  await A.p.goto(`${BASE}/review?package=${pkg.id}`); await A.p.waitForTimeout(1500);
  for (let i = 0; i < 3; i++) {
    const btn = A.p.locator('button:has-text("Advance to")').first();
    const label = await btn.innerText(); if (/Analyst Approved/.test(label)) break;
    await btn.click(); await A.p.waitForSelector('text=Package advanced'); await A.p.waitForTimeout(800);
  }
  await shot(A.p, '03-reconciliation-completed');

  step('[API] import FX and benchmark levels (analyst); reviewer approves (four-eyes)');
  const R = await login(b, 'reviewer@synthetic.example');
  const fx = fs.readFileSync(path.join(FIX, 'SYNTHETIC_fx_rates.csv'));
  await A.api('POST', '/fx/import', { multipart: { source: 'SYNTHETIC FX test rates', file: { name: 'SYNTHETIC_fx_rates.csv', mimeType: 'text/csv', buffer: fx } } });
  const bm = await A.api('POST', '/benchmarks/import', { multipart: { provider: 'Approved CSV import', source_description: 'SYNTHETIC test levels', file: { name: 'SYNTHETIC_benchmark_levels.csv', mimeType: 'text/csv', buffer: fs.readFileSync(path.join(FIX, 'SYNTHETIC_benchmark_levels.csv')) } } });
  for (const d of bm) if (!(d.validation?.errors || []).length) await R.api('POST', `/benchmarks/datasets/${d.id}/decision`, { status: 'approved', comment: 'SYNTHETIC levels checked' });

  step('[UI] portfolio comparison of three portfolios');
  await A.p.goto(`${BASE}/compare`); await A.p.waitForTimeout(1200);
  for (const n of ['JPM Global Balanced', 'Citi US Growth', 'Barclays GCC Income']) await A.p.check(`label:has-text("${n}") input[type=checkbox]`);
  await A.p.click('button:has-text("Compare")'); await A.p.waitForSelector('text=Explanation', { timeout: 60000 }); await A.p.waitForTimeout(1500);
  await shot(A.p, '04-compare');

  step('[UI] benchmark page');
  await A.p.goto(`${BASE}/benchmarks`); await A.p.waitForTimeout(1500); await shot(A.p, '05-benchmarks');

  step('[UI] presentation generation');
  await A.p.goto(`${BASE}/presentations`); await A.p.waitForTimeout(1500);
  await sel(A.p, 'Package').selectOption(String(pkg.id));
  for (const n of ['JPM Global Balanced', 'Citi US Growth', 'Barclays GCC Income']) await A.p.check(`label:has-text("${n}") input[type=checkbox]`);
  await A.p.click('button:has-text("Generate")'); await A.p.waitForSelector('text=Generated.', { timeout: 120000 }); await A.p.waitForTimeout(500);
  await shot(A.p, '06-presentation-generated');
  const dl = A.p.waitForEvent('download'); await A.p.locator('button:has-text("Download")').first().click();
  const f = await dl; const saved = path.join(OUT, f.suggestedFilename()); await f.saveAs(saved);
  step(`downloaded ${f.suggestedFilename()} (${fs.statSync(saved).size} bytes)`);

  if (process.env.NO_PUBLISH) { console.log('PAGE ERRORS', JSON.stringify(errors)); await b.close(); return; }
  step('[UI] analyst approval, then reviewer publishes (four-eyes)');
  await A.p.goto(`${BASE}/review?package=${pkg.id}`); await A.p.waitForTimeout(1500);
  await A.p.click('button:has-text("Advance to Analyst Approved")'); await A.p.waitForSelector('text=Package advanced');
  await R.p.goto(`${BASE}/review?package=${pkg.id}`); await R.p.waitForTimeout(1500);
  await R.p.click('button:has-text("Advance to Published")'); await R.p.waitForSelector('text=Package advanced'); await R.p.waitForTimeout(800);
  await shot(R.p, '07-published');

  step('[UI] read-only user sees only published outputs');
  const O = await login(b, 'readonly@synthetic.example');
  await O.p.goto(`${BASE}/reports`); await O.p.waitForTimeout(2000);
  await shot(O.p, '08-readonly-reports');
  const outs = await O.api('GET', `/outputs?client_id=1`);
  step(`read-only sees ${outs.length} outputs`);

  console.log('PAGE ERRORS', JSON.stringify(errors, null, 1));
  console.log(JSON.stringify({ package_id: pkg.id }));
  await b.close();
})().catch((e) => { console.error('FAILED', e); process.exit(1); });

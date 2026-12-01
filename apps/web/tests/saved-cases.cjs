const assert = require('node:assert/strict');

async function signIn(page) {
  await page.getByLabel('Password').fill(process.env.DEMO_PASSCODE);
  await page.getByRole('button', {name: 'Sign in'}).click();
}

module.exports = async function verifyCases(browser, page, mixed, scam, mixedText, fixtures) {
  const detail = '?view=cases&case=' + mixed.case_id;
  const savedCases = page.getByRole('link', {name: 'Saved cases', exact: true});
  const chat = page.getByRole('link', {name: 'Chat', exact: true});
  const body = page.getByRole('textbox', {name: 'Message', exact: true});
  const writes = [];
  const screenshots = process.env.CASE_SCREENSHOT_DIR;
  await page.setViewportSize({width:1100, height:850});
  page.on('request', req => { if (req.url().includes('/api/') && req.method() !== 'GET') writes.push(req.url()); });
  await body.fill('Keep this follow-up while I check the evidence');
  await savedCases.click();
  const row = page.locator('.case-row').first();
  assert.equal(await row.getAttribute('href'), detail);
  assert.match(await row.innerText(), /suspicious/i);
  if (screenshots) await page.screenshot({path: screenshots + '/saved-cases.png'});
  await row.focus();
  await row.press('Enter');
  await page.getByRole('heading', {name: 'Original submission'}).waitFor();
  assert.equal(await page.locator('.case-input').first().innerText(), mixedText);
  const text = await page.locator('.case-detail').innerText();
  for (const {result: {prediction}} of mixed.tool_results) {
    assert.ok(text.includes(prediction.label || prediction.decision));
    assert.ok(text.includes(prediction.score.toFixed(4)));
  }
  assert.ok(text.includes('Demo example'));
  assert.ok(text.includes('No matching saved reports.'));
  if (screenshots) {
    await page.setViewportSize({width:375, height:820});
    await page.screenshot({path: screenshots + '/case-details-phone.png', fullPage:true});
  }
  await page.reload();
  await page.getByRole('heading', {name: 'Original submission'}).waitFor();
  assert.equal(await page.locator('.case-detail').innerText(), text);
  await page.goBack();
  await row.waitFor();
  await page.goForward();
  await page.getByRole('link', {name: 'Open original chat'}).click();
  assert.equal(new URL(page.url()).searchParams.get('run'), mixed.run_id);
  await page.getByRole('log').getByText(mixedText, {exact:true}).waitFor();
  assert.equal(await body.inputValue(), 'Keep this follow-up while I check the evidence');
  await page.locator('.evidence').last().locator('summary').click();
  await page.locator('.evidence').last().getByRole('link',{name:'View case'}).click();
  assert.ok(page.url().endsWith(detail));

  // Another cookie jar can follow the same URL after signing in.
  const other = await browser.newPage({baseURL: process.argv[2]});
  try {
    await other.goto(page.url());
    await other.getByLabel('Password').waitFor();
    assert.equal(await other.locator('.case-input').count(), 0);
    await signIn(other);
    await other.getByRole('heading', {name:'Original submission'}).waitFor();
    assert.equal(await other.locator('.case-input').first().innerText(), mixedText);
    await other.goto('?view=cases&case=' + scam.case_id);
    await other.getByRole('heading',{name:'Message scored'}).waitFor();
    assert.equal(await other.locator('.case-input').last().innerText(), scam.tool_results[0].arguments.text);
    await other.context().clearCookies();
    await other.getByRole('link',{name:'All saved cases',exact:false}).click();
    await other.getByLabel('Password').waitFor();
    await other.goto('?view=cases&case=' + fixtures.failed);
    await signIn(other);
    await other.getByText('Lookup failed', {exact:true}).waitFor();
    const checks = other.locator('.finding').filter({has:other.getByRole('heading', {name:'Link phishing check'})});
    assert.equal(await checks.count(), 2);
    assert.ok((await checks.nth(0).innerText()).includes('warn'));
    assert.ok((await checks.nth(1).innerText()).includes('Link scoring failed.'));
    assert.notEqual(await checks.nth(0).locator('code').innerText(), await checks.nth(1).locator('code').innerText());
    assert.equal(await checks.locator('a').count(), 0);
    await other.getByRole('heading', {name:'Similar message candidates'}).waitFor();
    assert.ok((await other.locator('.case-detail').innerText()).includes('100.0% text similarity'));
    await other.setViewportSize({width:375,height:820});
    assert.ok(await other.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    await other.goto('?view=cases&case=00000000-0000-0000-0000-000000000000');
    await other.getByRole('alert').getByText('Case not found.').waitFor();
    await other.getByRole('link', {name:'All saved cases',exact:false}).click();
    await other.locator('.case-row').first().waitFor();
  } finally { await other.close(); }

  // Exercise list failures and an empty workspace without modifying stored cases.
  await page.route('**/api/cases', route => route.fulfill({status:503, json:{detail:'Unavailable'}}), {times:1});
  await savedCases.click();
  await page.getByRole('button', {name:'Retry'}).click();
  await row.waitFor();
  await chat.click();
  await page.route('**/api/cases', route => route.fulfill({json:{cases:[]}}), {times:1});
  await savedCases.click();
  await page.getByText(/No saved cases yet/).waitFor();
  assert.deepEqual(writes, []);
};

const {chromium} = require('playwright-core');
const assert = require('node:assert/strict');
(async () => {
 const browser = await chromium.launch({channel:'chrome', headless:true});
 try {
   const page = await browser.newPage({baseURL: process.argv[2]});
   page.setDefaultTimeout(95000);
   await page.goto(process.argv[2]);
   await page.getByLabel('Password').fill(process.env.DEMO_PASSCODE);
   await page.getByRole('button',{name:'Sign in'}).click();
   await page.getByText(/Live mode · GPT-6 Luna/).waitFor();
   async function send(text, expectedStages) {
     const turns = await page.locator('.turn').count();
     await page.getByLabel('Message',{exact:true}).fill(text);
     const pending = page.waitForResponse(r=>r.url().endsWith('/api/chat') && r.request().method()==='POST');
     await page.getByRole('button',{name:'Send',exact:true}).click();
     const response = await pending;
     assert.equal(response.status(),200,await response.text());
     const events = (await response.text()).trim().split('\n').map(line => JSON.parse(line));
     const final = events.at(-1);
     assert.equal(final.type, 'result', final.detail);
     assert.deepEqual(events.filter(e => e.type === 'status').map(e => e.stage), expectedStages);
     await page.locator('.turn').nth(turns+1).waitFor();
     return final.result;
   }
   // Hold the opening request until the optimistic message is visible.
   let release;
   const hold = new Promise(resolve => { release = resolve; });
   await page.route('**/api/chat', async route => { await hold; await route.continue(); }, {times:1});
   const firstTurn = send('https://example.com https://example.org',
     ['checking_link', 'checking_link', 'searching', 'searching', 'finalizing', 'preparing']);
   try {
     await page.getByRole('status').filter({hasText:'Thinking…'}).waitFor();
     assert.equal(await page.locator('.optimistic').innerText().then(t => t.includes('https://example.org')), true);
     await page.getByRole('link',{name:'Saved cases', exact:true}).click();
     await page.locator('.case-row').first().waitFor();
   } finally { release(); }
   // The turn finishes while the chat view is hidden.
   await page.waitForFunction(() => document.querySelectorAll('.assistant.turn').length === 1);
   await page.getByRole('link',{name:'Chat', exact:true}).click();
   const first = await firstTurn;
   await page.locator('.evidence summary').first().click();
   const details = await page.locator('.evidence').first().innerText();
   await page.locator('.evidence summary').first().click();
   assert.equal(first.route,'analyze');
   assert.equal(first.tool_results.length,2);
   for (const check of first.tool_results) {
     const pred = check.result.prediction;
     assert.equal(pred.decision,'open');
     assert.ok(first.reply.includes('Based on its hostname, '+pred.host+' looks safe to open. Double-check the address before entering a password or payment details.'));
     assert.ok(details.includes('Model score · '+pred.score.toFixed(4)));
     assert.ok(!first.reply.includes(pred.score.toFixed(4)));
   }
   assert.equal(first.case_id, null);
   assert.ok(first.reply.includes('Earlier reports'));
   async function verifyVisibleReply(turn) {
     const reply = page.locator('.assistant-reply').last();
     const visible = await reply.innerText();
     assert.doesNotMatch(visible, /\bdemo reports?\b/i);
     const citations = [...turn.reply.matchAll(/^([\da-f-]{36}) \((demo|user)\) — (.+)$/gm)];
     assert.equal(await reply.getByRole('link').count(), citations.length);
     for (const [,id] of citations) {
       assert.ok(!visible.includes(id));
       const link = reply.locator('a[href="?view=cases&case='+id+'"]').first();
       assert.ok((await link.innerText()).trim());
     }
     if (turn.route === 'analyze') {
       const findings = turn.reply.split('\n\nEarlier reports')[0].split('\n').filter(Boolean);
       for (const finding of findings) assert.ok(visible.includes(finding));
     }
   }
   await verifyVisibleReply(first);
   const question = await send('Have we seen that host before?', ['preparing']);
   assert.equal(question.route,'clarify');
   assert.equal(await page.locator('.assistant.turn').last().locator('details').count(), 0);
   const before = await page.getByRole('log').innerText();
   await page.reload();
   await page.locator('.turn').nth(3).waitFor();
   assert.equal(await page.getByRole('log').innerText(), before);
   const history = await send('The second one, please.', ['searching', 'preparing']);
   assert.equal(history.route,'history');
   assert.deepEqual(history.tool_results,[]);
   assert.deepEqual(history.related_reports.map(r=>r.arguments.hostname),['example.org']);
   await page.reload();
   await page.locator('.turn').nth(5).waitFor();
   assert.ok(history.reply.includes('(demo) — warn'));
   assert.ok(first.reply.includes('(demo) — warn'));
   await verifyVisibleReply(history);
   assert.ok(!history.reply.includes('Phishing model time'));
   const timings = [];
   for (const urls of [['https://example.org/login'], ['https://example.org/login', 'https://example.org/reset']]) {
     const timed = await send(urls.join(' '), [...urls.map(() => 'checking_link'), 'searching', 'finalizing', 'preparing']);
     assert.deepEqual(timed.related_reports.map(r => r.arguments.hostname), ['example.org']);
     assert.deepEqual(timed.tool_results.map(c => c.arguments.url), urls);
     const [findings, footer] = timed.reply.split('\n\nPhishing model time\n');
     assert.ok(findings.includes('Earlier reports'));
     const lines = footer.split('\n');
     assert.equal(lines.length, urls.length);
     for (const [i, line] of lines.entries()) {
       const [url, duration] = line.split(' — ');
       assert.equal(url, urls[i]);
       assert.match(duration, /^\d+\.\d{2} ms$/);
       const elapsed = timed.tool_results[i].result.prediction.time_ms;
       assert.ok(Number.isFinite(elapsed) && elapsed >= 0);
       assert.ok(Math.abs(parseFloat(duration) - elapsed) <= 0.005000001);
     }
     await page.reload();
     const turn = page.locator('.assistant.turn').last();
     await turn.locator('summary').waitFor();
     assert.ok(!(await turn.innerText()).includes('Phishing model time'));
     await turn.locator('summary').click();
     const cards = turn.locator('.check');
     assert.equal(await cards.count(), urls.length);
     for (const [i, url] of urls.entries()) {
       assert.equal(await cards.nth(i).locator('strong').innerText(), url);
       const ms = timed.tool_results[i].result.prediction.time_ms;
       assert.ok((await cards.nth(i).innerText()).includes('Phishing model time · '+ms.toFixed(2)+' ms'));
     }
     timings.push(lines);
   }
   const [scamText, normalText, mixedText] = JSON.parse(process.argv[3]);
   const messageStages = ['checking_message', 'searching', 'finalizing', 'preparing'];
   const scam = await send(scamText, messageStages);
   const readCases = async () => (await (await page.request.get('/api/cases')).json()).cases;
   const beforeNormal = await readCases();
   const normal = await send(normalText, messageStages);
   assert.deepEqual(await readCases(), beforeNormal);
   for (const [turn, label] of [[scam, 'scam'], [normal, 'legitimate']]) {
     assert.deepEqual(turn.tool_results.map(r => r.tool), ['analyze_message']);
     const pred = turn.tool_results[0].result.prediction;
     assert.equal(pred.label, label);
     assert.ok(!turn.reply.includes('Phishing model time'));
     assert.ok(turn.reply.includes(label === 'scam' ? 'This message looks like a scam.' : 'The model didn’t flag this message as a scam.'));
   }
   assert.ok(scam.case_id);
   assert.equal(normal.case_id, null);
   const submission = page.waitForRequest(r => r.url().endsWith('/api/chat') && r.method() === 'POST');
   const mixed = await send(mixedText, ['checking_message', 'checking_link', 'searching', 'searching', 'finalizing', 'preparing']);
   assert.deepEqual(mixed.tool_results.map(r => r.tool), ['analyze_message', 'analyze_url']);
   const [message, link] = mixed.tool_results;
   assert.equal(message.arguments.text, mixedText);
   assert.equal(message.result.prediction.label, 'scam');
   assert.ok(mixed.reply.includes('Don’t send the $50 gift card.'));
   assert.equal(link.result.prediction.host, 'example.org');
   assert.ok(mixed.reply.includes('Based on its hostname, example.org looks safe to open. Double-check the address before entering a password or payment details. That doesn’t make the message trustworthy.'));
   const mixedDetails = page.locator('.evidence').last();
   await mixedDetails.locator('summary').click();
   for (const check of mixed.tool_results) {
     const score = check.result.prediction.score.toFixed(4);
     assert.ok((await mixedDetails.innerText()).includes('Model score · '+score));
     assert.ok(!mixed.reply.includes(score));
   }
   const cards = mixedDetails.locator('.check');
   assert.equal(await cards.count(), 2);
   assert.ok(!(await cards.first().innerText()).includes('Phishing model time'));
   assert.ok((await cards.last().innerText()).includes('Phishing model time · '+link.result.prediction.time_ms.toFixed(2)+' ms'));
   await mixedDetails.locator('summary').click();
   assert.match(mixed.reply, /\n\nPhishing model time\nhttps:\/\/example\.org\/prize — \d+\.\d{2} ms$/);
   assert.equal(mixed.assessment, 'suspicious');
   assert.ok(mixed.case_id);
   const saved = await (await page.request.get('/api/cases/'+mixed.case_id)).json();
   assert.deepEqual(saved.tool_results.map(c=>c.result), mixed.tool_results.map(c=>c.result));
   const replay = await page.request.post('/api/chat', {data: (await submission).postDataJSON()});
   assert.deepEqual(await replay.json(), mixed);
   await page.reload();
   await page.locator('.assistant.turn').last().getByText('Current finding').waitFor();
   await verifyVisibleReply(mixed);
   await page.setViewportSize({width:375, height:800});
   assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
   assert.ok(await page.getByRole('button',{name:'Send',exact:true}).isVisible());
   assert.equal((await readCases()).length, beforeNormal.length + 1);
   await require('./saved-cases.cjs')(browser, page, mixed, scam, mixedText, JSON.parse(process.argv[4]));
   // Reopen a recorded mixed turn with an error and a result from before timing was available.
   await page.route('**/api/runs/'+mixed.run_id, async route => {
     const record = await (await route.fetch()).json();
     const turn = record.messages.at(-1);
     turn.tool_results = [
       {...message, result:{status:'error', reason_code:'model_unavailable', message:'Message scoring is unavailable.'}},
       {...link, result:{status:'ok', prediction:{host:'example.org', decision:'warn', reasons:['Recorded warning.']}, model_version:'v1'}}
     ];
     await route.fulfill({json:record});
   });
   await page.goto('?run='+mixed.run_id);
   const restored = page.locator('.assistant.turn').last().locator('details');
   await restored.locator('summary').click();
   const restoredCards = restored.locator('.check');
   assert.match(await restoredCards.first().innerText(), /Message scoring is unavailable/);
   assert.ok(!(await restoredCards.first().innerText()).includes('Phishing model time'));
   const older = await restoredCards.last().innerText();
   for (const value of ['Phishing model time · Unavailable', 'Recorded warning.', 'Model version · v1']) assert.ok(older.includes(value));
   console.log(JSON.stringify({run: first.run_id, timings, current: first.tool_results,
     messages: [scam.tool_results[0], normal.tool_results[0], message], link, case_id: mixed.case_id, mixed: mixed.assessment}));
 } finally { await browser.close(); }
})().catch(e=>{console.error(e);process.exitCode=1});

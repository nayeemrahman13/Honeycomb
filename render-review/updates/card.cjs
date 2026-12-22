const { webkit } = require('playwright');
const fs = require('node:fs');
const { pathToFileURL } = require('node:url');
const dest = process.argv[2];

(async () => {
  const fixture = JSON.parse(fs.readFileSync(dest + '.json', 'utf8'));
  const browser = await webkit.launch();
  try {
    const page = await browser.newPage();
    await page.route(/^https?:/, route => route.abort());
    await page.addInitScript(data => { window.__LESSON_FIXTURES__ = { update: data }; }, fixture);
    await page.goto(pathToFileURL('lesson_replay.html').href +
      '?fixture=update&motion=0&quick=1&composition=picture&surface=light&width=340');
    await page.addStyleTag({ content: '#toolbar,#status {visibility:hidden}' });
    await page.evaluate(() => document.fonts.ready);
    const card = page.locator('.hc-lesson-card');
    await card.waitFor({ timeout: 3000 });
    if (!(await card.innerText()).includes(fixture.input.beats[0].caption)) {
      throw Error('Honeycomb did not display the expected caption');
    }
    await card.screenshot({ path: dest + '.png' });
  } finally {
    await browser.close();
  }
})().catch(err => { console.error(err); process.exitCode = 1; });

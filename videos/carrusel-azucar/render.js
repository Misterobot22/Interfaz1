// Renderiza cada <section class="slide"> de carrusel.html a PNG 1440x1440.
// Uso: node render.js   (requiere playwright; Chromium ya viene instalado en el entorno)
const { chromium } = require('playwright');
const path = require('path');
(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({ viewport: { width: 1100, height: 1100 }, deviceScaleFactor: 1440 / 1080 });
  await page.goto('file://' + path.join(__dirname, 'carrusel.html'));
  await page.evaluate(() => document.fonts.ready);
  await page.waitForTimeout(400);
  const slides = await page.$$('.slide');
  for (let i = 0; i < slides.length; i++) {
    await slides[i].screenshot({ path: path.join(__dirname, `slide-${String(i + 1).padStart(2, '0')}.png`) });
  }
  console.log('slides:', slides.length);
  await browser.close();
})();

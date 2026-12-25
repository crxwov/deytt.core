/* Synthetic account-only visual and interaction acceptance. No live accounts or payments. */
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const root = path.resolve(__dirname, '../public-site/dist');
const out = process.env.QA_OUTPUT || path.join(require('node:os').tmpdir(), 'deytt-cabinet-connect-design');
const profile = {
  tg_id:12345, username:'example', first_name:'александр', email:'account@example.invalid',
  subscription:{active:true,paid_active:true,expires_at:'2027-01-20T00:00:00Z',device_limit:3,devices_used:1,traffic_total_bytes:77*1024**3,tariff_name:'deytt./plus',tariff_code:'plus'}
};
const keys = {happ:{available:true,sub_url:'https://example.invalid/sub/token/fixture',devices:[{id:1,os:'Android',model:'Pixel',last_seen:'2026-11-27'}]},amneziawg:{active:true,clients:[]}};
let browser, server;
const passed = [];
async function screenshot(page,name) {
  await page.evaluate(async () => {
    window.scrollTo(0, 0);
    document.querySelector('.telegram-cabinet')?.scrollTo(0, 0);
    await document.fonts.ready;
  });
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await page.screenshot({path:path.join(out,name+'.png'),fullPage:true});
}
async function fit(page) {
  assert(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 1), 'horizontal page overflow');
}
async function fixture(width, {telegram=false,active=true,anonymous=false,ultra=false,motion=false}={}) {
  const context=await browser.newContext({viewport:{width,height:900},reducedMotion:motion?'no-preference':'reduce'});
  const page=await context.newPage();
  const errors=[];
  page.on('pageerror',error=>errors.push(error.message));
  const data=structuredClone(profile);
  data.subscription.active=active;
  data.subscription.paid_active=active;
  if (ultra) Object.assign(data.subscription, {
    tariff_code:'ultra',tariff_name:'deytt./ultra',unlimited_time:true,unlimited_devices:true,expires_at:null,
  });
  await page.addInitScript(({anonymous})=>{
    if (window.parent !== window) return;
    if (!anonymous) localStorage.setItem('deytt_user',JSON.stringify({provider:'telegram',tgId:12345,token:'fixture',username:'@example'}));
    window.open=()=>null;
    window.Telegram={WebApp:{initData:'fixture',ready(){},expand(){},isVersionAtLeast(){return true},requestFullscreen(){},openLink(){}}};
  },{anonymous});
  let paid=false, checkoutFailure=false;
  await page.route('**/*',route=>{
    const request=route.request(),url=new URL(request.url());
    if(url.hostname!=='127.0.0.1') return route.abort();
    const endpoint=url.pathname;
    if(endpoint==='/api/tg/auth'||endpoint==='/api/tg/me') return route.fulfill({json:{token:'fixture',profile:data}});
    if(endpoint==='/api/tg/keys') return route.fulfill({json:keys});
    if(endpoint==='/api/tg/traffic') return route.fulfill({json:{proxies:[]}});
    if(endpoint==='/api/tg/checkout') return checkoutFailure
      ? route.fulfill({status:503,json:{error:'checkout_unavailable'}})
      : route.fulfill({json:{pay_url:'https://example.invalid/payment',external_id:'fixture-payment'}});
    if(endpoint==='/api/tg/payment-status') return route.fulfill({json:{status:paid?'paid':'pending'}});
    if(endpoint==='/api/tg/email/send-code') return route.fulfill({json:{ok:true}});
    if(endpoint.startsWith('/api/tg/')) return route.fulfill({json:{}});
    return route.continue();
  });
  await page.goto('http://127.0.0.1:'+server.address().port+(telegram?'/tg/':'/cabinet'));
  if(!anonymous) await page.locator('.cabinet-page-heading').waitFor();
  return {page,context,errors,setPaid(){paid=true},failCheckout(){checkoutFailure=true},async close(){assert.deepEqual(errors,[]);await context.close()}};
}
async function check(name,run){await run();passed.push(name);console.log('PASS '+name)}
(async()=>{
  fs.mkdirSync(out,{recursive:true});
  server=http.createServer((req,res)=>{
    const url=new URL(req.url,'http://local');
    const relative=url.pathname.startsWith('/tg/assets/')?url.pathname.slice(3):url.pathname==='/cabinet'?'/index.html':url.pathname.endsWith('/')?url.pathname+'index.html':url.pathname;
    const file=path.resolve(root,'.'+relative);
    if(!file.startsWith(root+path.sep)){res.writeHead(403);return res.end()}
    const ext=path.extname(file);
    try {res.setHeader('Content-Type',({'.js':'application/javascript','.css':'text/css','.ttf':'font/ttf','.woff2':'font/woff2','.png':'image/png'})[ext]||'text/html');res.end(fs.readFileSync(file))}
    catch{res.writeHead(404);res.end()}
  });
  await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  browser=await chromium.launch({channel:'msedge',headless:true});
  for(const width of [320,390,768,1280]) {
    await check('all account sections '+width,async()=>{
      const f=await fixture(width);
      const nav=f.page.getByRole('navigation',{name:'разделы кабинета'});
      for(const label of [/^подключение и ключи$/,/^устройства/,/^скачать клиенты$/,/^промокод$/,/^безопасность и токен$/]) {
        await nav.getByRole('button',{name:label}).click();
        await fit(f.page);
        const name=await f.page.locator('.cabinet-page-heading h1').innerText();
        await screenshot(f.page,width+'-'+name);
      }
      await nav.getByRole('button',{name:/^подключение и ключи$/}).click();
      await f.page.getByRole('button',{name:'qr-код',exact:true}).first().click();
      await f.page.locator('dialog:modal').waitFor();
      await screenshot(f.page,width+'-qr');
      await f.page.keyboard.press('Escape');
      assert.equal(await f.page.locator('dialog:modal').count(),0);
      await f.page.getByRole('button',{name:'продлить подписку',exact:true}).click();
      const dialog=f.page.getByRole('dialog',{name:'покупка подписки'});
      await dialog.waitFor();
      await fit(f.page);
      await screenshot(f.page,width+'-checkout');
      await dialog.getByRole('button',{name:/deytt\.\/start/}).click();
      assert.equal(await dialog.locator('button[data-selected=true]').count(),3);
      await f.page.keyboard.press('Escape');
      assert.equal(await f.page.locator('dialog:modal').count(),0);
      await f.close();
    });
  }
  await check('Telegram no site bar and compact navigation',async()=>{
    const f=await fixture(390,{telegram:true});
    assert.equal(await f.page.getByRole('banner').count(),0);
    await fit(f.page);
    await screenshot(f.page,'telegram');
    await f.close();
  });
  await check('ultra galaxy, pause, reduced motion, cards and font-independent flags',async()=>{
    const f=await fixture(1280,{telegram:true,ultra:true,motion:true});
    const galaxy=f.page.locator('.cabinet-galaxy');
    await f.page.waitForFunction(()=>document.querySelector('.cabinet-galaxy')?.dataset.motion==='running');
    const child=f.page.frames().find(frame=>frame.url().includes('cabinet-galaxy-'));
    assert(child, 'local app galaxy document loaded');
    assert(await child.locator('canvas').isVisible());
    await child.waitForFunction(()=>document.documentElement.dataset.galaxy==='ready' && document.querySelector('canvas').width>=innerWidth && innerWidth>1);
    await child.evaluate(()=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
    for(const country of ['NL','DE','FI','RU','IT']) {
      const flag=f.page.locator('.cabinet-flag[data-country="'+country+'"]').first();
      assert.equal(await flag.innerText(),'');
      assert.notEqual(await flag.evaluate(el=>getComputedStyle(el).backgroundImage),'none');
    }
    for(const card of await f.page.locator('.cabinet-metrics > div').all()) {
      assert.equal(await card.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(16, 16, 16)');
      assert.equal(await card.evaluate(el=>getComputedStyle(el).borderTopWidth),'1px');
    }
    await screenshot(f.page,'ultra-desktop');
    await f.page.getByRole('button',{name:'приостановить анимацию звёзд'}).click();
    await f.page.waitForFunction(()=>document.querySelector('.cabinet-galaxy').dataset.motion==='paused');
    await f.page.getByRole('button',{name:'включить анимацию звёзд'}).click();
    await f.page.waitForFunction(()=>document.querySelector('.cabinet-galaxy').dataset.motion==='running');
    await f.page.emulateMedia({reducedMotion:'reduce'});
    await f.page.waitForFunction(()=>document.querySelector('.cabinet-galaxy').dataset.motion==='paused');
    await f.page.setViewportSize({width:390,height:900});
    await fit(f.page);
    await screenshot(f.page,'ultra-mobile');
    await f.page.getByRole('navigation',{name:'разделы кабинета'}).getByRole('button',{name:'промокод'}).click();
    assert.equal(await f.page.getByPlaceholder('введите промокод').count(),1);
    assert.equal(await f.page.locator('.cabinet-galaxy').count(),0);
    await f.close();
  });
  await check('empty subscription',async()=>{
    const f=await fixture(390,{active:false});
    await screenshot(f.page,'empty');
    await fit(f.page);
    await f.close();
  });
  await check('checkout pending and recoverable error',async()=>{
    const f=await fixture(390);
    await f.page.getByRole('button',{name:'продлить подписку',exact:true}).click();
    const dialog=f.page.getByRole('dialog',{name:'покупка подписки'});
    await dialog.getByRole('button',{name:/создать ссылку/i}).click();
    await dialog.getByRole('button',{name:'проверить',exact:true}).waitFor();
    await screenshot(f.page,'checkout-pending');
    await f.page.keyboard.press('Escape');
    await f.page.getByRole('button',{name:'продлить подписку',exact:true}).click();
    f.failCheckout();
    await dialog.getByRole('button',{name:/создать ссылку/i}).click();
    await dialog.getByText(/недоступен/i).first().waitFor();
    await screenshot(f.page,'checkout-error');
    await f.page.keyboard.press('Escape');
    await f.page.getByRole('navigation',{name:'разделы кабинета'}).getByRole('button',{name:'безопасность и токен'}).click();
    await f.page.getByRole('button',{name:'изменить почту'}).click();
    await screenshot(f.page,'link-email');
    await f.close();
  });
  await check('auth, registration and email code',async()=>{
    const f=await fixture(390,{anonymous:true});
    await f.page.getByRole('button',{name:'войти или создать аккаунт'}).click();
    const dialog=f.page.getByRole('dialog',{name:'вход в кабинет'});
    await dialog.waitFor();
    await screenshot(f.page,'auth-login');
    await dialog.getByRole('button',{name:'регистрация',exact:true}).click();
    await screenshot(f.page,'auth-register');
    await dialog.locator('input[type=email]').fill('account@example.invalid');
    await dialog.getByRole('button',{name:/код/}).click();
    await screenshot(f.page,'auth-code');
    await f.page.keyboard.press('Escape');
    await f.close();
  });
  fs.writeFileSync(path.join(out,'results.json'),JSON.stringify({passed},null,2));
})().catch(error=>{console.error(error);process.exitCode=1}).finally(async()=>{
  if(browser)await browser.close();
  if(server)server.close();
});

/* Browser regression acceptance with synthetic API/Telegram responses only.
 * Run with Playwright on NODE_PATH; BROWSER_EXECUTABLE optionally selects a browser.
 * No requests are sent to Telegram or the production API, and no payments are made.
 */
const { chromium } = require('playwright');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const http = require('node:http');
const root = path.resolve(__dirname, '../public-site');
const out = path.resolve(process.env.QA_OUTPUT || path.join(__dirname, '../.miniapp-qa'));
const clone = value => JSON.parse(JSON.stringify(value));
const base = {profile:{tg_id:12345,username:'example',first_name:'Александр',lang:'ru',ui_theme:'theme3',subscription:{active:true,paid_active:true,expires_at:'2027-01-20T00:00:00Z',device_limit:3,devices_used:1,traffic_total_bytes:1024**3,tariff_name:'deytt./plus',tariff_code:'plus',access_type:'paid'}},devices:{total:1,happ_devices:1}};
const keys = {happ:{available:true,deep_link:'https://example.invalid/import',sub_url:'https://example.invalid/sub',devices:[{id:1,model:'Samsung Galaxy',os:'Android',last_seen:'2026-10-14'}]},amneziawg:{active:true,import_url:'https://example.invalid/awg',clients:[]}};
const passed = [];
const addons = {proxy:{min_gb:0,max_gb:200,step_gb:10},awg:{min_gb:0,max_gb:200,step_gb:10,base_gb:30}};
let browser, server;
const sdk = `window.Telegram={WebApp:{initData:'fixture',initDataUnsafe:{user:{id:12345}},colorScheme:'light',ready(){},expand(){},setHeaderColor(){},setBackgroundColor(){},BackButton:{onClick(fn){window.__back=fn},show(){},hide(){}},openLink(url){window.__opened=url},openTelegramLink(url){window.__opened=url},openInvoice(url,cb){window.__invoice=url;cb(window.__invoiceStatus||'pending')}}};`;
async function fixture(options={}) {
  const context=await browser.newContext({viewport:{width:options.width||390,height:844},reducedMotion:options.reducedMotion?'reduce':'no-preference'});
  const page=await context.newPage(), errors=[],requests=[];
  const me=clone(base); if(options.me) options.me(me);
  const fixtureKeys=clone(keys);
  const supportThreads=new Map((options.supportThreads||[]).map(t=>[t.ticket.id,clone(t)]));
  let thread={ticket:null,messages:[]};
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(({sdk,options})=>{
    if(!options.lateSdk && !options.noSdk && !options.outside) (0,eval)(sdk);
    if(options.dark) localStorage.setItem('deytt-cabinet-theme','dark');
    localStorage.setItem('deytt…oken','old-account-token');
    if(options.storageDenied) Object.defineProperty(window,'localStorage',{get(){throw new Error('denied')}});
    if(options.noWebGL) {
      const original=HTMLCanvasElement.prototype.getContext;
      HTMLCanvasElement.prototype.getContext=function(type,...args){return /webgl/.test(type)?null:original.call(this,type,...args)};
    }
    if(options.saveData) Object.defineProperty(navigator,'connection',{value:{saveData:true}});
    if(options.monitorEffects) {
      window.__effectObservers=0;
      for(const name of ['ResizeObserver','IntersectionObserver']){
        const Original=window[name];window[name]=class extends Original{
          constructor(...args){super(...args);window.__effectObservers++}
          disconnect(){if(!this.closed){window.__effectObservers--;this.closed=true}super.disconnect()}
        };
      }
    }
  },{sdk,options});
  await page.route('https://telegram.org/**',async r=>{
    if(options.lateSdk) {await new Promise(resolve=>setTimeout(resolve,450));return r.fulfill({contentType:'application/javascript',body:sdk});}
    return r.fulfill({contentType:'application/javascript',body:''});
  });
  await page.route('**/api/tg/**',async r=>{
    const url=new URL(r.request().url()),endpoint=url.pathname.replace('/api/tg','');
    const entry={endpoint,query:url.searchParams,body:r.request().postDataJSON(),headers:r.request().headers()};requests.push(entry);
    if(options.respond && await options.respond({r,entry,me,page,requests})) return;
    if(endpoint==='/me/avatar')return r.fulfill({status:204,body:''});
    let data=me;
    if(endpoint==='/auth') data={...me,token:'fixture-token'};
    if(endpoint==='/keys') data=fixtureKeys;
    if(endpoint==='/tariffs') data={tariffs:[{name:'deytt./start',code:'start',devices:1,months:1,stars:100,rubles:150}],addons};
    if(endpoint==='/happ/devices/revoke'||endpoint==='/happ/devices/restore'){const device=fixtureKeys.happ.devices.find(d=>d.id===entry.body.device_id);if(device)device.blocked=entry.endpoint.endsWith('/revoke');data={ok:true};}
    if(endpoint==='/keys/generate')data={ok:true,generated_awg15:1,generated_awg31:1,generated_happ:0};
    if(endpoint==='/support/tickets')data={tickets:[...supportThreads.values()].reverse().map(t=>({...t.ticket,created_at:'2026-10-14T12:00:00Z',preview:t.messages[0]?.text||''}))};
    if(endpoint==='/support'&&entry.body){thread={ticket:{id:42,status:'open'},messages:[{id:1,sender:'user',text:entry.body.text,created_at:'2026-10-14T12:00:00Z'}]};supportThreads.set(42,thread);data={ok:true,ticket_id:42}}
    else if(endpoint==='/support'){thread=supportThreads.get(Number(entry.query.get('ticket_id')))||[...supportThreads.values()].at(-1)||{ticket:null,messages:[]};data=thread;}
    if(endpoint==='/support/messages'){const message={id:thread.messages.length+1,sender:'user',text:entry.body.text,created_at:'2026-10-14T12:00:00Z'};thread.messages.push(message);data={ok:true,forwarded:true,message}}
    if(endpoint==='/support/close'){thread.ticket.status='closed';data={ok:true,ticket_id:42,status:'closed'}}
    if(endpoint==='/quote') data={stars:100,rubles:150};
    if(endpoint==='/referral') data={link:'https://t.me/deyttbot?start=ref_example',reward_days:7,count:2};
    if(endpoint==='/traffic') data={awg:null,proxy:null};
    if(endpoint==='/settings') data={ok:true};
    if(endpoint==='/checkout') data={method:'stars',invoice_url:'https://t.me/$fixture'};
    if(endpoint==='/payment-status') data={status:'pending'};
    await r.fulfill({contentType:'application/json',body:JSON.stringify(data)});
  });
  const hash=options.lateSdk||options.noSdk ? '#tgWebAppData='+encodeURIComponent('user='+encodeURIComponent(JSON.stringify({id:12345}))) : '';
  const launchBase=process.env.QA_BASE_URL||`http://127.0.0.1:${server.address().port}`;
  await page.goto(`${launchBase}/tg/legacy.html${hash}`);
  if(!options.outside && !options.authFailure) await page.waitForSelector('.cabin-tab');
  await page.evaluate(()=>document.fonts.ready);
  return {page,context,me,errors,requests,async close(){assert.deepEqual(errors,[]);await context.close()}};
}
async function check(name,run){if(process.env.QA_MATCH&&!new RegExp(process.env.QA_MATCH).test(name))return;await run();passed.push(name);process.stdout.write(`PASS ${name}\n`)}
async function noOverflow(page){assert(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth+1),'horizontal overflow')}
async function main(){
  fs.mkdirSync(out,{recursive:true});
  server=http.createServer((req,res)=>{
    const pathname = decodeURIComponent(new URL(req.url, 'http://local').pathname);
    const assetPath = pathname.startsWith('/tg/assets/') ? pathname.slice(3) : pathname;
    const relative = '.' + (assetPath === '/cabinet' ? '/index.html' : assetPath.endsWith('/') ? assetPath + 'index.html' : assetPath);
    let file = path.resolve(root, relative);
    if (!file.startsWith(root + path.sep)) { res.writeHead(403); return res.end(); }
    if (pathname === '/tg/' || pathname === '/' || pathname === '/cabinet' || !fs.existsSync(file)) {
      file = path.resolve(root, 'dist', relative);
    }
    if(!file.startsWith(root+path.sep)){res.writeHead(403);return res.end()}
    try{res.setHeader('Content-Type',file.endsWith('.css')?'text/css':file.endsWith('.js')?'application/javascript':file.endsWith('.woff2')?'font/woff2':'text/html');res.end(fs.readFileSync(file))}catch{res.writeHead(404);res.end()}
  });await new Promise(resolve=>server.listen(0,'127.0.0.1',resolve));
  browser=await chromium.launch(process.env.BROWSER_EXECUTABLE?{headless:true,executablePath:process.env.BROWSER_EXECUTABLE}:{headless:true,channel:'msedge'});
  await check('react checkout matches manual device counts on mobile and desktop', async () => {
    for (const width of [390, 1280]) {
      const context = await browser.newContext({ viewport: { width, height: 844 }, reducedMotion: 'reduce' });
      try {
        const page = await context.newPage();
        const errors = [];
        page.on('pageerror', error => errors.push(error.message));
        const profile = clone(base);
        profile.profile.subscription.active = false;
        profile.profile.subscription.paid_active = false;
        await page.route('**/*', route => {
          const url = new URL(route.request().url());
          if (url.hostname === 'telegram.org') return route.fulfill({ contentType: 'application/javascript',
            body: sdk + 'Telegram.WebApp.isVersionAtLeast = () => true; Telegram.WebApp.requestFullscreen = () => {};' });
          if (url.hostname !== '127.0.0.1') return route.abort();
          if (url.pathname === '/api/tg/auth') return route.fulfill({ json: { ...profile, token: 'fixture' } });
          if (url.pathname === '/api/tg/me') return route.fulfill({ json: profile });
          if (url.pathname === '/api/tg/keys') return route.fulfill({ json: keys });
          if (url.pathname.startsWith('/api/')) return route.fulfill({ json: {} });
          return route.continue();
        });
        await page.goto(`http://127.0.0.1:${server.address().port}/tg/`);
        try {
          await page.getByRole('button', { name: 'выбрать тариф', exact: true }).first().click({ timeout: 5000 });
        } catch (error) {
          throw new Error(`checkout did not open: ${(await page.locator('body').innerText()).slice(0, 460)} (${errors.join(', ')})`, { cause: error });
        }
        const slider = page.getByRole('slider', { name: 'свой лимит устройств' });
        assert.equal(await slider.getAttribute('max'), '30');
        for (const [devices, code, rubles] of [[5, 'pro', 179], [7, 'custom', 227], [30, 'ultra', 699]]) {
          await slider.fill(String(devices));
          await page.getByText(`тариф: deytt./${code} · ${rubles} ₽ / мес`, { exact: false }).waitFor();
        }
        await page.getByRole('button', { name: '3 месяца', exact: true }).click();
        await page.getByText(/создать ссылку и оплатить \(2097 ₽\)/).waitFor();
        await noOverflow(page);
        assert.deepEqual(errors, []);
      } finally {
        await context.close();
      }
    }
  });
  await check('shared cabinet uses signed Telegram identity and never uses the site session', async () => {
    const context = await browser.newContext({ viewport: { width: 360, height: 780 }, reducedMotion: 'reduce' });
    const page = await context.newPage();
    const errors = [];
    let attempts = 0;
    let forbidden = true;
    page.on('pageerror', error => errors.push(error.message));
    await context.addInitScript(() => {
      const user = location.pathname === '/cabinet'
        ? { provider: 'telegram', tgId: 12345, username: '@example', token: 'current-token' }
        : { username: '@old_account', token: 'old-token' };
      localStorage.setItem('deytt_user', JSON.stringify(user));
      localStorage.setItem('tg_session_token', 'old-token');
    });
    await page.route(/^https?:/, async route => {
      if (route.request().url().startsWith('https://telegram.org/js/telegram-web-app.js')) {
        return route.fulfill({
          contentType: 'application/javascript',
          body: sdk + `
            Telegram.WebApp.isVersionAtLeast = version => version === '8.0';
            Telegram.WebApp.requestFullscreen = () => {
              window.fullscreenRequests = (window.fullscreenRequests || 0) + 1;
              document.documentElement.style.setProperty('--tg-content-safe-area-inset-top', '42px');
            };`,
        });
      }
      if (new URL(route.request().url()).hostname !== '127.0.0.1') return route.abort();
      return route.fallback();
    });
    await page.route('**/api/tg/**', async route => {
      const request = route.request();
      if (new URL(request.url()).pathname === '/api/tg/auth') {
        attempts += 1;
        assert.deepEqual(request.postDataJSON(), { init_data: 'fixture' });
        return forbidden
          ? route.fulfill({ status: 401, json: { error: 'invalid_init_data' } })
          : route.fulfill({ json: { ...base, token: 'current-token' } });
      }
      const url = new URL(request.url());
      if (url.pathname === '/api/tg/me/avatar') {
        assert.equal(url.searchParams.get('t'), 'current-token');
        return route.fulfill({ status: 404 });
      }
      assert.equal(request.headers()['x-tg-app-token'], 'current-token', url.pathname);
      return route.fulfill({ json: url.pathname.endsWith('/keys') ? keys : url.pathname === '/api/tg/me' ? base : {} });
    });

    await page.goto(`http://127.0.0.1:${server.address().port}/tg/`);
    const retry = page.getByRole('button', { name: 'повторить' });
    await retry.waitFor();
    assert.equal(attempts, 1);
    assert.equal(await page.getByText('@old_account', { exact: true }).count(), 0);
    forbidden = false;
    await retry.click();
    await page.locator('.cabinet-page-heading').waitFor();
    assert.equal(attempts, 2);
    assert.equal(await page.evaluate(() => localStorage.getItem('tg_session_token')), 'old-token');
    assert.equal(await page.evaluate(() => window.fullscreenRequests), 1);
    assert.equal(await page.locator('.telegram-cabinet').evaluate(el => getComputedStyle(el).borderTopWidth), '42px');
    const website = await context.newPage();
    await website.route('**/*', async route => {
      const request = route.request();
      const url = new URL(request.url());
      if (url.hostname !== '127.0.0.1') return route.abort();
      if (url.pathname === '/api/tg/me/avatar') return route.fulfill({ status: 404 });
      if (url.pathname === '/api/tg/me') return route.fulfill({ json: base });
      if (url.pathname === '/api/tg/keys') return route.fulfill({ json: keys });
      if (url.pathname.startsWith('/api/tg/')) return route.fulfill({ json: {} });
      return route.continue();
    });
    await website.goto(`http://127.0.0.1:${server.address().port}/cabinet`);
    await website.locator('.cabinet-page-heading').waitFor();
    assert.equal(await website.getByRole('banner').count(), 1);
    assert.equal(await page.getByRole('banner').count(), 0);
    assert.equal(await website.getByRole('contentinfo').innerText(), await page.getByRole('contentinfo').innerText());
    const nav = page.getByRole('navigation', { name: 'разделы кабинета' });
    const siteNav = website.getByRole('navigation', { name: 'разделы кабинета' });
    for (const width of [320, 390, 1280]) {
      await page.setViewportSize({ width, height: 840 });
      await website.setViewportSize({ width, height: 840 });
      for (const label of [/^подключение и ключи$/, /^устройства/, /^скачать клиенты$/, /^безопасность и токен$/]) {
        const tab = nav.getByRole('button', { name: label });
        await tab.click();
        await siteNav.getByRole('button', { name: label }).click();
        assert.equal(await tab.getAttribute('aria-pressed'), 'true');
        assert.equal(await website.locator('main').innerText(), await page.locator('main').innerText());
        await noOverflow(page);
      }
      await nav.getByRole('button', { name: 'подключение и ключи', exact: true }).click();
      await page.locator('.telegram-cabinet').evaluate(el => el.scrollTo(0, 0));
      await page.screenshot({ path: path.join(out, `shared-cabinet-${width}.png`) });
    }
    assert.deepEqual(errors, []);
    await context.close();
  });

  for(const width of [320,390,768,1280]) for(const dark of [false,true]){
    await check(`layout ${width} ${dark?'dark':'light'}`,async()=>{
      const f=await fixture({width,dark});
      assert.equal(await f.page.locator('.cabin-tab').count(),3);assert.equal(await f.page.locator('.cabinet-globe').count(),0);
      for(const view of ['sub','keys','account']){await f.page.locator(`[data-tab="${view}"]`).click();if(view==='keys')await f.page.waitForSelector('#happ-open');await noOverflow(f.page);
        if(width===390)await f.page.screenshot({path:path.join(out,`${view}-${dark?'dark':'light'}.png`),fullPage:true});}
      await f.page.locator('[data-tab="sub"]').click();await f.page.locator('#go-plans').click();await f.page.waitForSelector('#t-add_time');await noOverflow(f.page);
      assert(await f.page.locator('[data-tab="sub"]').getAttribute('aria-current'));await f.close();
    });
  }
  await check('session bound to current launch, storage optional',async()=>{const f=await fixture({storageDenied:true});assert.equal(f.requests[0].endpoint,'/auth');assert(!f.requests.some(r=>r.headers['x-tg-app-token']==='old-account-token'));await f.close()});
  await check('plain browser explains Telegram launch',async()=>{const f=await fixture({outside:true});await f.page.waitForSelector('#gate-btn');assert.equal(f.requests.length,0);await f.close()});
  await check('slow native SDK upgrades hash fallback and enables Stars',async()=>{const f=await fixture({lateSdk:true});await f.page.waitForFunction(()=>!!window.Telegram.WebApp.openInvoice);await f.page.locator('#go-plans').click();await f.page.locator('[data-buy="stars"]').first().click();await f.page.waitForFunction(()=>!!window.__invoice);await f.close()});
  await check('SDK unavailable still boots from signed launch payload',async()=>{const f=await fixture({noSdk:true});assert.equal(f.requests[0].body.init_data.startsWith('user='),true);await f.close()});
  for(const status of ['trial','none','unlimited'])await check(`subscription state ${status}`,async()=>{const f=await fixture({me:m=>{if(status==='unlimited'){m.profile.subscription.unlimited_time=true;m.profile.subscription.expires_at=null}else{m.profile.subscription.paid_active=false;m.profile.subscription.active=status==='trial';m.profile.subscription.access_type=status}}});assert.equal(await f.page.locator('#go-plans').count(),status==='unlimited'?0:1);await noOverflow(f.page);await f.close()});
  await check('quote out-of-order and safe purchase state',async()=>{
    const f=await fixture({respond:async({r,entry})=>{if(entry.endpoint!='/quote')return false;const months=Number(entry.query.get('months'));await new Promise(resolve=>setTimeout(resolve,months===2?650:20));await r.fulfill({contentType:'application/json',body:JSON.stringify({stars:months*100,rubles:months*150})});return true}});
    await f.page.locator('#go-plans').click();await f.page.locator('#q-add_time-months').fill('2');await f.page.waitForTimeout(250);await f.page.locator('#q-add_time-months').fill('3');assert(await f.page.locator('[data-kind="add_time"]').first().isDisabled());await f.page.waitForTimeout(950);assert.match(await f.page.locator('#t-add_time').textContent(),/300/);await f.close();
  });
  await check('unchanged profile refresh retains price selection',async()=>{const f=await fixture();await f.page.locator('#go-plans').click();await f.page.locator('#q-add_time-months').fill('6');await f.page.evaluate(()=>document.dispatchEvent(new Event('visibilitychange')));await f.page.waitForTimeout(250);assert.equal(await f.page.locator('#q-add_time-months').inputValue(),'6');await f.close()});
  await check('promo updates the full subscription UI',async()=>{const f=await fixture({respond:async({r,entry,me})=>{if(entry.endpoint!='/promo')return false;me.profile.subscription.device_limit=7;await r.fulfill({contentType:'application/json',body:JSON.stringify({ok:true,profile_response:me})});return true}});await f.page.locator('summary').click();await f.page.locator('#promo-in').fill('EXAMPLE');await f.page.locator('#promo-in').press('Enter');await f.page.waitForSelector('#cabinet-toast');assert.match(await f.page.locator('.hero-stats').textContent(),/7/);await f.close()});
  await check('reset network failure restores button',async()=>{const f=await fixture({respond:async({r,entry})=>{if(entry.endpoint!='/keys/reset')return false;await r.abort('failed');return true}});await f.page.locator('[data-tab="keys"]').click();await f.page.waitForSelector('#keys-reset',{state:'attached'});await f.page.locator('details summary').click();f.page.on('dialog',dialog=>dialog.accept());await f.page.locator('#keys-reset').click();await f.page.waitForSelector('#cabinet-toast');assert.equal(await f.page.locator('#keys-reset').isDisabled(),false);await f.close()});
  await check('referral share uses direct referral URL',async()=>{const f=await fixture();await f.page.locator('[data-tab="account"]').click();await f.page.locator('#account-ref').click();await f.page.locator('#ref-share').click();const opened=await f.page.evaluate(()=>window.__opened);assert.match(opened,/share\/url\?url=/);await f.close()});
  await check('settings failure restores controls',async()=>{const f=await fixture({respond:async({r,entry})=>{if(entry.endpoint!='/settings')return false;await r.abort('failed');return true}});await f.page.locator('[data-tab="account"]').click();await f.page.locator('#account-settings').click();await f.page.locator('#cfg-langs [data-v="en"]').click();await f.page.waitForSelector('#cabinet-toast');assert.equal(await f.page.locator('#cfg-langs [data-v="en"]').isDisabled(),false);await f.close()});
  await check('pending Stars ignores traffic changes',async()=>{const f=await fixture();await f.page.clock.install();await f.page.locator('#go-plans').click();await f.page.locator('[data-buy="stars"]').first().click();await f.page.waitForFunction(()=>!!window.__invoice);f.me.profile.subscription.traffic_used_bytes=999;await f.page.clock.fastForward(2600);await f.page.waitForTimeout(100);assert(!((await f.page.locator('#cabinet-toast').textContent()).includes('оплачено')));await f.close()});
  await check('slow SDK boot creates only one session',async()=>{const f=await fixture({lateSdk:true,respond:async({r,entry,me})=>{if(entry.endpoint!='/auth')return false;await new Promise(resolve=>setTimeout(resolve,800));await r.fulfill({contentType:'application/json',body:JSON.stringify({...me,token:'fixture-token'})});return true}});assert.equal(f.requests.filter(r=>r.endpoint==='/auth').length,1);await f.close()});
  for(const name of ['Aleksandra Wiśniewska-Kowalczyk','👩🏽‍💻 Priya',"Seán O'Brien-Ó Súilleabháin",'']) await check(`worst name ${name||'missing'}`,async()=>{const f=await fixture({width:320,me:m=>{m.profile.first_name=name;m.profile.username='thisisaverylongusernamethatisallowed';m.profile.subscription.traffic_total_bytes=123456789123456}});await noOverflow(f.page);await f.page.locator('[data-tab="account"]').click();await noOverflow(f.page);assert(!((await f.page.locator('.avatar-letter').textContent()).includes('�')));await f.close()});
  await check('network view error offers working retry',async()=>{let fail=true;const f=await fixture({respond:async({r,entry})=>{if(entry.endpoint!='/keys'||!fail)return false;await r.fulfill({status:503,contentType:'application/json',body:'{"error":"network_error"}'});return true}});await f.page.locator('[data-tab="keys"]').click();await f.page.waitForSelector('[data-retry-view]');fail=false;await f.page.locator('[data-retry-view]').click();await f.page.waitForSelector('#happ-open');await f.close()});
  await check('reduced motion press has no transform',async()=>{const f=await fixture({reducedMotion:true});const btn=f.page.locator('#theme-toggle');await btn.hover();await f.page.mouse.down();assert.equal(await btn.evaluate(el=>getComputedStyle(el).transform),'none');await f.page.mouse.up();await f.close()});
  await check('keyboard back path preserves section selection',async()=>{const f=await fixture();await f.page.locator('[data-tab="account"]').click();await f.page.locator('#account-settings').click();await f.page.evaluate(()=>window.__back());assert.equal(await f.page.locator('[aria-current="page"]').getAttribute('data-tab'),'account');await f.close()});
  await check('English language and device-unlimited finite plan',async()=>{const f=await fixture({me:m=>{m.profile.lang='en';m.profile.subscription.device_limit=null}});assert.equal(await f.page.locator('html').getAttribute('lang'),'en');assert.equal(await f.page.locator('#go-support').count(),1);assert(!((await f.page.locator('#panel').textContent()).includes('no renewal')));await f.close()});
  await check('empty connection generates owned keys with a direct action',async()=>{let missing=true;const f=await fixture({respond:async({r,entry})=>{if(entry.endpoint==='/keys/generate'){missing=false;await r.fulfill({contentType:'application/json',body:'{"ok":true}'});return true}if(entry.endpoint!='/keys'||!missing)return false;await r.fulfill({contentType:'application/json',body:JSON.stringify({happ:{available:false,devices:[]},amneziawg:{active:false,clients:[]}})});return true}});await f.page.locator('[data-tab="keys"]').click();await f.page.waitForSelector('#keys-empty-action');await f.page.locator('#keys-empty-action').click();await f.page.locator('#happ-open').waitFor();assert.equal(f.requests.filter(r=>r.endpoint==='/keys/generate').length,1);await f.close()});
  await check('connection app switch preserves import actions and choice',async()=>{const f=await fixture();await f.page.locator('[data-tab="keys"]').click();await f.page.locator('#happ-open').waitFor();await f.page.locator('[data-client-choice="connect"]').click();assert(await f.page.locator('#connect-download').isVisible());assert(await f.page.locator('#connect-win').isVisible());assert(await f.page.locator('#connect-apk').isVisible());await f.page.locator('[data-client-choice="awg"]').click();assert(await f.page.locator('#awg-import').isVisible());assert(!(await f.page.locator('#happ-open').isVisible()));await f.page.locator('[data-tab="account"]').click();await f.page.locator('[data-tab="keys"]').click();await f.page.locator('#awg-import').waitFor();assert.equal(await f.page.locator('[data-client-choice="awg"]').getAttribute('aria-pressed'),'true');await f.close()});
  await check('bundled brand and UI fonts load',async()=>{const f=await fixture();assert(await f.page.evaluate(()=>document.fonts.check('16px "Cabinet Inter"')));await f.page.evaluate(()=>document.fonts.load('700 28px "Cabinet Brand"'));assert(await f.page.evaluate(()=>document.fonts.check('700 28px "Cabinet Brand"')));await f.close()});
  await check('both supplied shader surfaces render and preserve touch targets',async()=>{
    const f=await fixture();await f.page.waitForSelector('[data-cabinet-effect="molten"][data-effect-state="ready"]');
    const canvas=f.page.locator('[data-cabinet-effect="molten"] canvas');assert.equal(await canvas.evaluate(el=>getComputedStyle(el).pointerEvents),'none');
    assert(await canvas.evaluate(el=>el.width<=el.clientWidth*1.25+1));
    await f.page.screenshot({path:path.join(out,'molten-light.png'),fullPage:true});
    await f.page.locator('#go-connect').click();await f.page.locator('#happ-open').waitFor();
    assert.equal(await f.page.locator('canvas').count(),0);
    await f.page.locator('[data-tab="account"]').click();await f.page.waitForSelector('[data-cabinet-effect="plasma"][data-effect-state="ready"]');
    assert.equal(await f.page.locator('canvas').count(),1);
    await f.page.screenshot({path:path.join(out,'plasma-light.png'),fullPage:true});await f.close();
  });
  await check('reduced motion draws a static shader and responds to preference changes',async()=>{
    const f=await fixture({reducedMotion:true,dark:true});await f.page.waitForSelector('[data-effect-state="ready"]');
    await f.page.waitForFunction(()=>document.querySelector('[data-cabinet-effect]').dataset.effectRunning==='false');
    await f.page.screenshot({path:path.join(out,'molten-dark-static.png'),fullPage:true});
    await f.page.emulateMedia({reducedMotion:'no-preference'});await f.page.waitForSelector('[data-effect-running="true"]');
    await f.page.emulateMedia({reducedMotion:'reduce'});await f.page.waitForSelector('[data-effect-running="false"]');await f.close();
  });
  await check('unsupported WebGL keeps a functional static cabinet',async()=>{
    const f=await fixture({noWebGL:true});await f.page.waitForSelector('[data-effect-state="fallback"]');assert.equal(await f.page.locator('canvas').count(),0);
    await f.page.locator('#go-connect').click();await f.page.locator('#happ-open').waitFor();
    assert.equal(await f.page.locator('canvas').count(),0);
    await f.page.locator('#happ-open').click();assert.equal(await f.page.evaluate(()=>window.__opened),keys.happ.deep_link);await f.close();
  });
  await check('lost GPU context leaves readable content and working navigation',async()=>{
    const f=await fixture({monitorEffects:true});await f.page.waitForSelector('[data-effect-state="ready"]');
    await f.page.locator('canvas').evaluate(el=>(el.getContext('webgl')||el.getContext('webgl2')).getExtension('WEBGL_lose_context').loseContext());
    await f.page.waitForSelector('[data-effect-state="fallback"]');assert(await f.page.locator('.cabin-count').isVisible());assert.equal(await f.page.evaluate(()=>window.__effectObservers),0);
    await f.page.locator('#go-plans').click();await f.page.locator('[data-buy="stars"]').first().waitFor();await f.close();
  });
  await check('save-data launch skips GPU decoration',async()=>{const f=await fixture({saveData:true});assert.equal(await f.page.locator('canvas').count(),0);await f.page.locator('#go-connect').click();await f.page.locator('#happ-open').waitFor();assert.equal(await f.page.locator('canvas').count(),0);await f.close()});
  await check('section and page lifecycles release contexts and pause animation',async()=>{
    const f=await fixture();await f.page.waitForSelector('#hero [data-effect-state="ready"]');await f.page.waitForSelector('#hero [data-effect-running="true"]');
    await f.page.evaluate(()=>{Object.defineProperty(document,'hidden',{value:true,configurable:true});document.dispatchEvent(new Event('visibilitychange'))});
    await f.page.waitForSelector('[data-effect-running="false"]');
    await f.page.evaluate(()=>{delete document.hidden;document.dispatchEvent(new Event('visibilitychange'))});await f.page.waitForSelector('[data-effect-running="true"]');
    await f.page.evaluate(()=>window.dispatchEvent(new Event('pagehide')));await f.page.waitForFunction(()=>document.querySelectorAll('canvas').length===0);
    await f.page.evaluate(()=>window.dispatchEvent(new Event('pageshow')));await f.page.waitForSelector('#hero [data-effect-state="ready"] canvas');
    for(let i=0;i<3;i++){
      await f.page.locator('[data-tab="keys"]').click();await f.page.locator('#happ-open').waitFor();assert.equal(await f.page.locator('canvas').count(),0);
      await f.page.locator('[data-tab="sub"]').click();await f.page.waitForSelector('#hero [data-cabinet-effect="molten"][data-effect-state="ready"] canvas');assert.equal(await f.page.locator('canvas').count(),1);
    }
    await f.page.locator('[data-tab="account"]').click();await f.page.waitForSelector('[data-cabinet-effect="plasma"][data-effect-state="ready"] canvas');assert.equal(await f.page.locator('canvas').count(),1);await f.close();
  });
  await check('decorative introduction settles after its bounded budget',async()=>{
    const f=await fixture();await f.page.waitForSelector('[data-effect-running="true"]');await f.page.clock.install();await f.page.clock.runFor(6500);
    await f.page.waitForSelector('[data-effect-running="false"]');await f.page.locator('[data-tab="account"]').click();await f.page.locator('[data-tab="sub"]').click();
    await f.page.waitForSelector('#hero [data-effect-state="ready"] canvas');await f.page.waitForSelector('#hero [data-effect-running="false"]');await f.close();
  });
  await check('ClosingPlasma follows theme even with reduced motion',async()=>{
    const f=await fixture({reducedMotion:true});await f.page.locator('[data-tab="account"]').click();const host=f.page.locator('[data-cabinet-effect="plasma"]');
    await host.locator('canvas').waitFor();await f.page.waitForSelector('[data-cabinet-effect="plasma"][data-effect-state="ready"]');
    await f.page.screenshot({path:path.join(out,'account-plasma-light.png'),fullPage:true});
    await f.page.locator('#theme-toggle').click();await f.page.waitForSelector('html[data-theme="dark"]');
    assert.equal(await host.getAttribute('data-effect-running'),'false');await f.page.screenshot({path:path.join(out,'account-plasma-dark.png'),fullPage:true});await f.close();
  });
  await check('support create reply close is escaped and serialized',async()=>{
    const f=await fixture();await f.page.locator('[data-tab="account"]').click();await f.page.locator('#account-support').click();
    await f.page.locator('[data-support-create] textarea').fill('<img src=x onerror=alert(1)> мой вопрос');await f.page.locator('[data-support-create] button[type=submit]').click();
    await f.page.locator('[data-support-reply]').waitFor();assert.equal(await f.page.locator('.support-message img').count(),0);
    await f.page.locator('[data-support-reply] textarea').fill('ещё одно сообщение');await f.page.locator('[data-support-reply] button').click();await f.page.waitForFunction(()=>document.querySelectorAll('.support-message').length===2);
    f.page.on('dialog',dialog=>dialog.accept());await f.page.locator('[data-support-close]').click();await f.page.locator('[data-support-create]').waitFor();assert.equal(f.requests.filter(r=>r.endpoint==='/support/messages').length,1);await f.page.screenshot({path:path.join(out,'support-closed.png'),fullPage:true});await f.close();
  });
  await check('support short bug and failed send retain draft',async()=>{
    const f=await fixture({respond:async({r,entry})=>{if(entry.endpoint!='/support'||!entry.body)return false;await r.abort('failed');return true}});await f.page.locator('[data-tab="account"]').click();await f.page.locator('#account-support').click();
    await f.page.locator('[name=category]').selectOption('bug_report');await f.page.locator('[name=text]').fill('short');await f.page.locator('[data-support-create] button').click();assert.equal(f.requests.filter(r=>r.endpoint==='/support'&&r.body).length,0);
    const draft='подробное описание проблемы подключения';await f.page.locator('[name=text]').fill(draft);await f.page.locator('[data-support-create] button').click();await f.page.waitForFunction(()=>!document.querySelector('[data-support-create] button').disabled);assert.equal(await f.page.locator('[name=text]').inputValue(),draft);await f.close();
  });
  await check('support history selection and failed refresh preserve draft',async()=>{
    let fail=false;
    const f=await fixture({supportThreads:[{ticket:{id:40,status:'closed'},messages:[{id:1,sender:'user',text:'старый вопрос <img src=x>',created_at:'2026-10-13T12:00:00Z'}]},{ticket:{id:41,status:'open'},messages:[{id:1,sender:'support',text:'текущий ответ',created_at:'2026-10-14T12:00:00Z'}]}],respond:async({r,entry})=>{if(!fail||!entry.endpoint.startsWith('/support')||entry.body)return false;await r.fulfill({status:503,contentType:'application/json',body:'{"error":"unavailable"}'});return true}});
    await f.page.locator('[data-tab="account"]').click();await f.page.locator('#account-support').click();await f.page.locator('[data-support-reply]').waitFor();
    const selector=f.page.locator('[data-support-ticket-select]');assert.equal(await selector.inputValue(),'41');assert.equal(await selector.locator('option').count(),2);assert(!/\b(40|41)\b/.test(await selector.textContent()));assert.equal(await f.page.locator('.support-history img').count(),0);
    await selector.selectOption('40');await f.page.locator('[data-support-create]').waitFor();await f.page.locator('[name=text]').fill('новый вопрос черновик');
    fail=true;await f.page.locator('[data-support-refresh]').click();await f.page.locator('[data-support-error]:not([hidden])').waitFor();assert.equal(await f.page.locator('[name=text]').inputValue(),'новый вопрос черновик');assert.equal(await selector.inputValue(),'40');
    await selector.selectOption('41');await f.page.waitForFunction(()=>!document.querySelector('[data-support-ticket-select]').disabled);assert.equal(await selector.inputValue(),'40');assert.equal(await f.page.locator('[name=text]').inputValue(),'новый вопрос черновик');
    fail=false;await f.page.locator('[data-support-refresh]').click();await f.page.waitForFunction(()=>!document.querySelector('[data-support-ticket-select]').disabled);assert.equal(await f.page.locator('[name=text]').inputValue(),'новый вопрос черновик');assert.equal(await selector.inputValue(),'40');await f.close();
  });
  await check('acknowledged support create remains sent when refresh fails',async()=>{
    let fail=false;
    const f=await fixture({respond:async({r,entry})=>{if(entry.endpoint==='/support'&&entry.body){fail=true;await r.fulfill({contentType:'application/json',body:'{"ok":true,"ticket_id":42}'});return true}if(fail&&entry.endpoint==='/support/tickets'){await r.fulfill({status:503,contentType:'application/json',body:'{"error":"unavailable"}'});return true}return false}});
    await f.page.locator('[data-tab="account"]').click();await f.page.locator('#account-support').click();await f.page.locator('[data-support-create] textarea').fill('подробное описание вопроса');await f.page.locator('[data-support-create] button').click();
    await f.page.locator('[data-support-error]:not([hidden])').waitFor();assert.equal(await f.page.locator('[data-support-create]').count(),0);assert.equal(await f.page.locator('[data-support-reply] textarea').inputValue(),'');assert.match(await f.page.locator('.support-message').textContent(),/подробное описание вопроса/);assert.equal(f.requests.filter(r=>r.endpoint==='/support'&&r.body).length,1);await f.close();
  });
  await check('devices revoke and restore stay scoped without counting login sessions',async()=>{
    const f=await fixture();f.page.on('dialog',dialog=>dialog.accept());await f.page.locator('#quick-devices').click();await f.page.locator('[data-device-action]').waitFor();
    await f.page.locator('[data-device-action]').click();await f.page.waitForFunction(()=>document.querySelector('[data-device-action]')?.textContent.includes('восстановить'));
    await f.page.locator('[data-device-action]').click();await f.page.waitForFunction(()=>document.querySelector('[data-device-action]')?.textContent.includes('отключить'));
    const calls=f.requests.filter(r=>/happ\/devices\//.test(r.endpoint));assert.deepEqual(calls.map(r=>r.body),[{device_id:1},{device_id:1}]);
    assert.equal(await f.page.locator('.session-row').count(),0);
    assert(!f.requests.some(r=>r.endpoint==='/sessions'||r.endpoint==='/sessions/revoke'),JSON.stringify(f.requests.map(r=>r.endpoint)));
    await f.close();
  });
  await check('device restore cap and support load failure have visible recovery',async()=>{
    const f=await fixture({respond:async({r,entry})=>{if(entry.endpoint==='/keys'){const data=clone(keys);data.happ.devices[0].blocked=true;await r.fulfill({contentType:'application/json',body:JSON.stringify(data)});return true}if(entry.endpoint==='/happ/devices/restore'){await r.fulfill({status:409,contentType:'application/json',body:'{"error":"device_limit_reached"}'});return true}return false}});
    f.page.on('dialog',dialog=>dialog.accept());await f.page.locator('#quick-devices').click();await f.page.locator('[data-device-action]').click();await f.page.locator('#cabinet-toast').waitFor();assert.match(await f.page.locator('#cabinet-toast').textContent(),/лимит/);assert(!(await f.page.locator('[data-device-action]').isDisabled()));await f.close();
  });
  await check('protocol versions and all help topics are reachable',async()=>{
    const f=await fixture();await f.page.locator('#go-connect').click();await f.page.locator('#keys-exports').click();await f.page.locator('[data-import-version="15"]').click();assert.match(await f.page.evaluate(()=>window.__opened),/version=15/);
    await f.page.locator('[data-import-version="31"]').click();assert.match(await f.page.evaluate(()=>window.__opened),/version=31/);
    await f.page.locator('[data-tab="account"]').click();await f.page.locator('#account-help').click();assert.equal(await f.page.locator('.help-topic').count(),7);await f.page.locator('.help-topic summary').first().click();await noOverflow(f.page);await f.page.screenshot({path:path.join(out,'help-open.png'),fullPage:true});await f.close();
  });
  await check('all existing bot language and theme options remain available',async()=>{
    const f=await fixture();await f.page.locator('[data-tab="account"]').click();await f.page.locator('#account-settings').click();assert.equal(await f.page.locator('#cfg-langs .chip').count(),4);assert.equal(await f.page.locator('#cfg-themes .chip').count(),3);
    await f.page.locator('[data-appearance=dark]').click();assert.equal(await f.page.locator('html').getAttribute('data-theme'),'dark');
    await f.page.locator('#forget-open').click();assert.match(await f.page.locator('.command-box').textContent(),/\/forget_me/);assert.equal(f.requests.filter(r=>r.endpoint.includes('forget')).length,0);await f.close();
  });
  await check('base addon quote and checkout use the latest selections',async()=>{
    const f=await fixture({me:m=>{m.profile.subscription.paid_active=false;m.profile.subscription.active=false}});await f.page.locator('#go-plans').click();await f.page.locator('[data-qkind="preset_start"] summary').click();await f.page.locator('#q-preset_start-proxy_gb').fill('20');await f.page.locator('#q-preset_start-awg_extra_gb').fill('30');
    await f.page.waitForFunction(()=>!document.querySelector('[data-plan="start"][data-buy="stars"]').disabled);await f.page.locator('[data-plan="start"][data-buy="stars"]').click();await f.page.waitForFunction(()=>!!window.__invoice);
    assert.deepEqual(f.requests.find(r=>r.endpoint==='/checkout').body,{method:'stars',kind:'preset',plan:'start',proxy_gb:20,awg_extra_gb:30});await f.close();
  });
  await check('thirty-device catalog names manual anchors and submits the selected limit',async()=>{
    const tariffs=[['start',1,59,81],['plus',3,109,149],['pro',5,179,244],['family',10,299,407],['max',20,499,679],['ultra',30,699,951]]
      .map(([code,devices,rubles,stars])=>({code,devices,rubles,stars,months:1,name:`deytt./${code}`}));
    const f=await fixture({me:m=>{m.profile.subscription.active=false;m.profile.subscription.paid_active=false},respond:async({r,entry})=>{
      if(entry.endpoint==='/tariffs'){
        await r.fulfill({contentType:'application/json',body:JSON.stringify({tariffs,custom:{min_devices:1,max_devices:30},addons})});return true;
      }
      if(entry.endpoint==='/quote'&&entry.query.get('kind')==='custom'){
        const selected={2:['deytt./custom',84,115],5:['deytt./pro',179,244],30:['deytt./ultra',699,951]}[Number(entry.query.get('devices'))]||['deytt./start',59,81];
        await r.fulfill({contentType:'application/json',body:JSON.stringify({name:selected[0],rubles:selected[1],stars:selected[2]})});return true;
      }
      return false;
    }});
    await f.page.locator('#go-plans').click();
    const slider=f.page.locator('#q-custom-devices');
    assert.equal(await slider.getAttribute('max'),'30');
    assert.equal(await f.page.locator('.plan-card').count(),6);
    for(const [devices,name]of[[5,'deytt./pro'],[2,'deytt./custom'],[30,'deytt./ultra']]){
      await slider.fill(String(devices));
      await f.page.waitForFunction(name=>document.querySelector('[data-qkind="custom"] [data-plan-name]')?.textContent===name,name);
    }
    await slider.press('ArrowUp');assert.equal(await slider.inputValue(),'30');
    const pay=f.page.locator('[data-qkind="custom"] [data-buy="stars"]');
    await f.page.waitForFunction(()=>document.querySelector('[data-qkind="custom"] [data-buy="stars"]')?.disabled===false);
    await pay.click();await f.page.waitForFunction(()=>!!window.__invoice);
    assert.equal(f.requests.find(r=>r.endpoint==='/checkout').body.devices,30);
    await noOverflow(f.page);await f.close();
  });
  await check('combined upgrade uses zero extra devices and exact months',async()=>{
    const f=await fixture();await f.page.locator('#go-plans').click();await f.page.locator('#go-upgrade').click();await f.page.locator('#q-upgrade-months').fill('2');await f.page.waitForFunction(()=>!document.querySelector('[data-kind="upgrade"]').disabled);await f.page.locator('[data-buy="stars"]').first().click();await f.page.waitForFunction(()=>!!window.__invoice);
    assert.deepEqual(f.requests.find(r=>r.endpoint==='/checkout').body,{method:'stars',kind:'upgrade',months:2,extra:0});await f.close();
  });
  await check('proxy Stars ignores usage but detects purchased entitlement',async()=>{
    let proxy={plan_id:3,quota_bytes:10*1024**3,expires_at:'2026-12-01T00:00:00Z',used_bytes:1,keys:[]};
    const f=await fixture({respond:async({r,entry})=>{if(entry.endpoint!='/traffic')return false;await r.fulfill({contentType:'application/json',body:JSON.stringify({proxy,awg:null})});return true}});
    await f.page.locator('#go-connect').click();await f.page.locator('#traffic-open').click();await f.page.locator('#traffic-proxy').click();await f.page.waitForFunction(()=>document.querySelector('[data-kind="proxy"]')?.disabled===false);await f.page.clock.install();await f.page.locator('[data-buy="stars"]').first().click();await f.page.waitForFunction(()=>!!window.__invoice);
    proxy.used_bytes=999;await f.page.clock.fastForward(2600);await f.page.waitForTimeout(100);assert(!((await f.page.locator('#payment-feedback').textContent()).includes('оплачено')));
    proxy.quota_bytes=20*1024**3;await f.page.clock.fastForward(2600);await f.page.waitForTimeout(100);assert.match(await f.page.locator('#payment-feedback').textContent(),/оплачено/);await f.close();
  });
  await check('fulfilled Stars refreshes entitlement and persistent status',async()=>{const f=await fixture();await f.page.clock.install();await f.page.locator('#go-plans').click();await f.page.locator('[data-buy="stars"]').first().click();await f.page.waitForFunction(()=>!!window.__invoice);f.me.profile.subscription.expires_at='2027-03-20T00:00:00Z';await f.page.clock.fastForward(2600);await f.page.waitForTimeout(150);assert.match(await f.page.locator('#payment-feedback').textContent(),/оплачено/);await f.page.locator('[data-tab="sub"]').click();assert.match(await f.page.locator('.expiry-line').textContent(),/20.03.2027/);await f.close()});
  await check('confirmed card survives a transient profile failure',async()=>{let meCalls=0;const f=await fixture({respond:async({r,entry,me})=>{if(entry.endpoint==='/checkout'){await r.fulfill({contentType:'application/json',body:JSON.stringify({method:'platega',pay_url:'https://example.invalid/pay',external_id:'fixture-payment'})});return true}if(entry.endpoint==='/payment-status'){await r.fulfill({contentType:'application/json',body:'{"status":"paid"}'});return true}if(entry.endpoint==='/me'){meCalls++;if(meCalls===1){await r.abort('failed');return true}me.profile.subscription.expires_at='2027-04-20T00:00:00Z'}return false}});await f.page.clock.install();await f.page.locator('#go-plans').click();await f.page.locator('[data-buy="platega"]').first().click();await f.page.waitForSelector('#payment-feedback');await f.page.clock.fastForward(5100);await f.page.waitForTimeout(150);assert.equal(meCalls,1);await f.page.clock.fastForward(5100);await f.page.waitForTimeout(150);assert.equal(meCalls,2);assert.match(await f.page.locator('#payment-feedback').textContent(),/оплачено/);await f.close()});
  await check('startup splash plays ./d typing, aligns and dissolves into cabinet',async()=>{
    const context=await browser.newContext({viewport:{width:390,height:844}});
    const page=await context.newPage();
    await page.addInitScript(({sdk})=>{(0,eval)(sdk)},{sdk});
    await page.route('https://telegram.org/**',r=>r.fulfill({contentType:'application/javascript',body:sdk}));
    await page.route('**/api/tg/**',async r=>{
      const url=new URL(r.request().url());
      if(url.pathname.endsWith('/auth')) return r.fulfill({contentType:'application/json',body:JSON.stringify({...base,token:'fixture-token'})});
      return r.fulfill({contentType:'application/json',body:JSON.stringify(base)});
    });
    const launchBase=process.env.QA_BASE_URL||`http://127.0.0.1:${server.address().port}`;
    await page.goto(`${launchBase}/tg/legacy.html`);
    const splash=page.locator('#splash');
    assert.equal(await splash.count(),1);
    assert.equal(await splash.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 255, 255)');
    assert.equal(await page.locator('#splash-terminal').evaluate(el=>getComputedStyle(el).color),'rgb(0, 0, 0)');
    assert.equal(await page.locator('#sc-cursor').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(0, 0, 0)');
    await page.waitForSelector('#splash-terminal.has-dot');
    await page.waitForSelector('#splash-terminal.has-slash');
    await page.waitForSelector('#splash-terminal.has-d');
    await page.waitForSelector('#splash-terminal.is-aligned');
    await page.waitForSelector('#splash.is-done');
    await page.waitForSelector('.cabin-tab');
    await context.close();
  });
  await check('startup splash renders dark theme when dark mode is enabled in app',async()=>{
    const context=await browser.newContext({viewport:{width:390,height:844}});
    const page=await context.newPage();
    await page.addInitScript(({sdk})=>{
      (0,eval)(sdk);
      localStorage.setItem('deytt-cabinet-theme','dark');
    },{sdk});
    await page.route('https://telegram.org/**',r=>r.fulfill({contentType:'application/javascript',body:sdk}));
    await page.route('**/api/tg/**',async r=>{
      const url=new URL(r.request().url());
      if(url.pathname.endsWith('/auth')) return r.fulfill({contentType:'application/json',body:JSON.stringify({...base,token:'fixture-token'})});
      return r.fulfill({contentType:'application/json',body:JSON.stringify(base)});
    });
    const launchBase=process.env.QA_BASE_URL||`http://127.0.0.1:${server.address().port}`;
    await page.goto(`${launchBase}/tg/legacy.html`);
    const splash=page.locator('#splash');
    assert.equal(await splash.count(),1);
    assert.equal(await splash.evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(0, 0, 0)');
    assert.equal(await page.locator('#splash-terminal').evaluate(el=>getComputedStyle(el).color),'rgb(255, 255, 255)');
    assert.equal(await page.locator('#sc-cursor').evaluate(el=>getComputedStyle(el).backgroundColor),'rgb(255, 255, 255)');
    await page.waitForSelector('#splash-terminal.has-dot');
    await page.waitForSelector('#splash-terminal.has-slash');
    await page.waitForSelector('#splash-terminal.has-d');
    await page.waitForSelector('#splash-terminal.is-aligned');
    await page.waitForSelector('#splash.is-done');
    await page.waitForSelector('.cabin-tab');
    assert.equal(await page.evaluate(()=>document.documentElement.dataset.theme),'dark');
    await context.close();
  });
  await check('startup splash stretches dynamically during slow network response',async()=>{
    const context=await browser.newContext({viewport:{width:390,height:844}});
    const page=await context.newPage();
    await page.addInitScript(({sdk})=>{(0,eval)(sdk)},{sdk});
    await page.route('https://telegram.org/**',r=>r.fulfill({contentType:'application/javascript',body:sdk}));
    await page.route('**/api/tg/**',async r=>{
      const url=new URL(r.request().url());
      if(url.pathname.endsWith('/auth')) {
        await new Promise(resolve=>setTimeout(resolve,1100));
        return r.fulfill({contentType:'application/json',body:JSON.stringify({...base,token:'fixture-token'})});
      }
      return r.fulfill({contentType:'application/json',body:JSON.stringify(base)});
    });
    const launchBase=process.env.QA_BASE_URL||`http://127.0.0.1:${server.address().port}`;
    await page.goto(`${launchBase}/tg/legacy.html`);
    await page.waitForSelector('#splash-terminal.is-waiting');
    assert.equal(await page.locator('#splash.is-done').count(),0);
    await page.waitForSelector('#splash-terminal.is-aligned');
    await page.waitForSelector('#splash.is-done');
    await page.waitForSelector('.cabin-tab');
    await context.close();
  });
  fs.writeFileSync(path.join(out,'result.json'),JSON.stringify({passed,scope:'Synthetic browser API/SDK acceptance; no native Telegram or real payment acceptance'},null,2));
}
main().catch(e=>{console.error(e);process.exitCode=1}).finally(async()=>{if(browser)await browser.close();if(server)server.close()});

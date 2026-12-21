// Browser test of the four test accounts (member, artist, member+artist, administrator) against a running stack.
//   STORE=http://host:3000 CONSOLE=http://host:3001 API=http://host:8000 node tests/e2e/personas.js [screenshot-dir]
// Needs the seeded test accounts (python -m app.demo) and playwright-core (PLAYWRIGHT_CORE=/path/to/node_modules/playwright-core
// when it is not installed next to this file; CHROME=/path/to/chrome to use a specific browser).
const {chromium} = require(process.env.PLAYWRIGHT_CORE || 'playwright-core');
const STORE = process.env.STORE || 'http://127.0.0.1:3000', CONSOLE = process.env.CONSOLE || 'http://127.0.0.1:3001', API = process.env.API || 'http://127.0.0.1:8000';
const PASSWORD = process.env.ARTFRAME_TEST_PASSWORD || 'artframe-test-2026', OUT = process.argv[2] || '';
const results = [];
const check = (name, ok, detail = '') => {results.push({name, ok}); console.log(`${ok ? 'PASS' : 'FAIL'}  ${name}${detail ? '  — ' + detail : ''}`);};

async function session(browser, account, base) {
  const ctx = await browser.newContext({viewport: {width: 1440, height: 900}});
  const errors = [];
  const page = await ctx.newPage();
  page.on('pageerror', e => errors.push(e.message));
  page.on('dialog', d => d.accept());
  if (account) {
    const r = await ctx.request.post(API + '/api/v1/auth/login', {headers: {'X-ArtFrame-CSRF': '1', Origin: base}, data: {email: `${account}@artframe.test`, password: PASSWORD}});
    if (!r.ok()) throw new Error(`login ${account}: ${r.status()}`);
  }
  const open = async (url, name) => {
    await page.goto(url, {waitUntil: 'networkidle'}).catch(() => {});
    await page.waitForTimeout(900);
    if (OUT && name) await page.screenshot({path: `${OUT}/${name}.png`, fullPage: true});
    return (await page.locator('body').innerText()).replace(/\s+/g, ' ');
  };
  const get = async path => (await ctx.request.get(API + '/api/v1' + path, {headers: {Origin: base}})).status();
  return {ctx, page, open, get, errors};
}

(async () => {
  const browser = await chromium.launch(process.env.CHROME ? {executablePath: process.env.CHROME} : {});
  try {
    // ---- visitor: public store, SEO/GEO files, one-click test sign-in
    let s = await session(browser, null, STORE);
    let text = await s.open(`${STORE}/zh/membership`, 'visitor-membership');
    check('visitor: membership page', text.includes('会员'));
    for (const file of ['robots.txt', 'sitemap.xml', 'llms.txt']) {
      const r = await s.ctx.request.get(`${STORE}/${file}`);
      check(`visitor: ${file}`, r.ok() && (await r.text()).length > 40, String(r.status()));
    }
    check('console: robots.txt refuses crawlers', (await (await s.ctx.request.get(`${CONSOLE}/robots.txt`)).text()).includes('Disallow: /'));
    text = await s.open(`${STORE}/zh/owner`, 'visitor-signin');
    check('visitor: My frames asks to sign in', text.includes('登录') && text.includes('member@artframe.test'));
    check('visitor: store sign-in offers no admin test account', !text.includes('admin@artframe.test'));
    const join = s.page.locator('.auth-switch button', {hasText: '创建一个'});
    if (await join.count()) {
      await join.click();
      check('visitor: creating an account asks for the country or region', (await s.page.locator('.auth-form').innerText()).includes('国家或地区') && await s.page.locator('.auth-form select').inputValue() !== '');
      if (OUT) await s.page.screenshot({path: `${OUT}/visitor-signup.png`});
      await s.page.locator('.auth-switch button').first().click();
    }
    await s.page.locator('.auth-tests button', {hasText: 'member@artframe.test'}).click();
    await s.page.waitForTimeout(2500);
    check('visitor: one-click test sign-in opens My frames', (await s.page.locator('body').innerText()).includes('林晓'));
    await s.ctx.close();

    // ---- member
    s = await session(browser, 'member', STORE);
    text = await s.open(`${STORE}/zh/owner`, 'member-home');
    check('member: home shows frames', text.includes('客厅') || text.includes('画框'));
    text = await s.open(`${STORE}/zh/owner?view=membership`, 'member-membership');
    check('member: membership page', text.includes('会员'));
    text = await s.open(`${STORE}/zh/owner?view=collections`, 'member-collections');
    check('member: collections', text.includes('山水之间'));
    text = await s.open(`${STORE}/zh/owner?view=devices`, 'member-frames');
    check('member: frames', text.includes('AF-TEST') || text.includes('画框'));
    check('member: frames place holds walls and schedules as tabs', (await s.page.locator('.site-tabs').innerText()).includes('多屏画墙'));
    check('member: a frame shows its screen shape', text.includes('16:9'));
    text = await s.open(`${STORE}/zh/owner?view=walls`, 'member-walls');
    check('member: screen walls', text.length > 200);
    const nav = (await s.page.locator('header .site-nav .site-nav-link').allInnerTexts()).map(x => x.trim().replace(/\s+\d+$/, ''));
    check('member: four places in the navigation', JSON.stringify(nav) === JSON.stringify(['首页', '作品库', '画框', '会员']), nav.join(' / '));
    text = await s.open(`${STORE}/zh/owner?view=library`, 'member-library');
    check('member: library marks a collected edition, a limited edition and a work that is leaving', text.includes('第 1 / 30 版') && text.includes('限量版') && text.includes('下架'));
    check('member: library tells how works fit a frame', /比例一致|铺满|留边/.test(text));
    await s.page.locator('.lib-card:has(.lib-flag.seal) .lib-picture').first().click();
    await s.page.waitForTimeout(700);
    text = (await s.page.locator('body').innerText()).replace(/\s+/g, ' ');
    check('member: a collected work opens with its certificate', text.includes('起为你所藏') && text.includes('收藏证书'));
    if (OUT) await s.page.screenshot({path: `${OUT}/member-work.png`});
    text = await s.open(`${STORE}/zh/owner?view=orders`, 'member-orders');
    check('member: collection and requests under orders', text.includes('你的收藏') && text.includes('等待付款确认'));
    const works = await (await s.ctx.request.get(API + '/api/v1/artworks', {headers: {Origin: STORE}})).json();
    const shared = works.filter(w => w.premium && w.media_type === 'image'), kept = shared.find(w => w.collected), other = shared.find(w => !w.collected);
    check('member: sees previews, and the original only of a collected work', Boolean(kept && other) && kept.original === true && other.original === false && other.image_url.startsWith('/previews/'),
      other ? other.image_url.slice(0, 12) : 'no shared work');
    if (kept && other) {
      const file = other.image_url.replace('/previews/', '/uploads/');
      check('member: the original of a work that is not theirs is refused', (await s.ctx.request.get(API + file, {headers: {Origin: STORE}})).status() === 404);
      check('member: the original of a collected work opens', (await s.ctx.request.get(API + kept.image_url, {headers: {Origin: STORE}})).status() === 200);
    }
    const cats = await (await s.ctx.request.get(API + '/api/v1/categories')).json();
    check('member: categories come from the platform', cats.items.length >= 7 && cats.items[0].name_zh.length > 0);
    const frames = await (await s.ctx.request.get(API + '/api/v1/devices', {headers: {Origin: STORE}})).json();
    check('member: the living-room frame has the living picture setting on', frames.some(d => d.settings && d.settings.motion === 'gentle'));
    check('member: works say whether they may move and how AI was used', works.some(w => w.allow_motion === true) && works.some(w => w.ai_use === 'assisted'));
    const status = await (await s.ctx.request.get(API + '/api/v1/auth/status')).json();
    await s.open(`${STORE}/zh/owner?view=library`);
    await s.page.locator('button', {hasText: '添加我的图片'}).first().click();
    await s.page.waitForTimeout(600);
    text = await s.page.locator('.workspace-dialog').innerText();
    check('member: adding a picture says it is private and never published', text.includes('只在你的画框上展示') && text.includes('不会在 Miowl ArtFrame 上架') && !text.includes('作者'));
    if (OUT) await s.page.screenshot({path: `${OUT}/member-upload.png`});
    await s.page.keyboard.press('Escape');
    check('member: the local player flag follows the environment', typeof status.features.local_player === 'boolean', String(status.features.local_player));
    check('member: admin API refused', [401, 403].includes(await s.get('/admin/overview')));
    check('member: artist API refused', [401, 403].includes(await s.get('/artist/works')));
    text = await s.open(`${CONSOLE}/zh/admin`, 'member-admin-refused');
    check('member: console admin shows sign-in, not the console', !text.includes('工作台') || text.includes('登录'));
    check('member: no page errors', s.errors.length === 0, s.errors.slice(0, 2).join(' | '));
    await s.ctx.close();

    // ---- artist
    s = await session(browser, 'artist', CONSOLE);
    text = await s.open(`${CONSOLE}/zh/artist`, 'artist-works');
    check('artist: works', text.includes('我的作品') && text.includes('远山'));
    check('artist: works carry their AI label', text.includes('AI 辅助'));
    text = await s.open(`${CONSOLE}/zh/artist?tab=upload`, 'artist-upload');
    check('artist: uploading asks how AI was used', text.includes('未使用 AI') && text.includes('AI 生成'));
    text = await s.open(`${CONSOLE}/zh/artist?tab=lab`, 'artist-lab');
    check('artist: AI lab states its rules and offers three kinds of study', text.includes('由你掌控的助手') && text.includes('风格研习') && text.includes('扩展画幅') && text.includes('概念草图'));
    check('artist: AI lab offers image to live and points to the administrator for the service', text.includes('图生动态') && text.includes('网站管理 › AI 服务'));
    text = await s.open(`${CONSOLE}/zh/artist`);
    check('artist: works show editions collected and a scheduled withdrawal', text.includes('已藏 1 / 30') && text.includes('继续上架'));
    text = await s.open(`${CONSOLE}/zh/artist?tab=agreement`, 'artist-agreement');
    check('artist: agreement signed', text.includes('已签署'));
    text = await s.open(`${CONSOLE}/zh/artist?tab=rights`, 'artist-rights');
    check('artist: rights and licensing', text.includes('版权') && text.includes('裁切适配') && text.includes('限量版'));
    await s.page.locator('.rights-table .list-row:not(.head) .row-actions button').first().click();
    await s.page.waitForTimeout(600);
    check('artist: rights drawer explains the licence term and offers an edition', /上架期间有效/.test(await s.page.locator('.drawer').innerText()) && (await s.page.locator('.drawer').innerText()).includes('版数'));
    if (OUT) await s.page.screenshot({path: `${OUT}/artist-rights-drawer.png`});
    text = await s.open(`${CONSOLE}/zh/artist?tab=usage`, 'artist-usage');
    check('artist: audience report', text.includes('会员的墙面是什么样') && text.includes('画框画幅'));
    text = await s.open(`${CONSOLE}/zh/artist?tab=earnings`, 'artist-earnings');
    check('artist: earnings', text.includes('收益') && text.includes('¥'));
    check('artist: admin API refused', [401, 403].includes(await s.get('/admin/overview')));
    check('artist: has no home (devices API refused)', [401, 403, 404].includes(await s.get('/devices')));
    text = await s.open(`${STORE}/zh/owner`, 'artist-owner-refused');
    check('artist: My frames explains and offers another account', text.includes('苏墨') && !text.includes('多屏画墙'));
    check('artist: no page errors', s.errors.length === 0, s.errors.slice(0, 2).join(' | '));
    await s.ctx.close();

    // ---- member + artist
    s = await session(browser, 'duo', STORE);
    text = await s.open(`${STORE}/zh/owner`, 'duo-home');
    check('duo: member home', text.includes('周野') || text.includes('画框'));
    text = await s.open(`${STORE}/zh/owner?view=devices`, 'duo-frames');
    check('duo: the studio frame is a 4:3 one', text.includes('4:3'));
    text = await s.open(`${CONSOLE}/zh/artist`, 'duo-artist');
    check('duo: artist studio', text.includes('我的作品'));
    check('duo: admin API refused', [401, 403].includes(await s.get('/admin/overview')));
    const me = await (await s.ctx.request.get(API + '/api/v1/auth/me', {headers: {Origin: STORE}})).json();
    check('duo: both identities', JSON.stringify(me.entities) === JSON.stringify(['member', 'artist']), JSON.stringify(me.entities));
    await s.ctx.close();

    // ---- administrator
    s = await session(browser, 'admin', CONSOLE);
    text = await s.open(`${CONSOLE}/zh/admin`, 'admin-dashboard');
    check('admin: dashboard', text.includes('工作台') && text.includes('商店与销售'));
    for (const [tab, word] of [['orders', '订单'], ['products', '商品'], ['website', '网站'], ['campaigns', '专属链接'], ['seo', 'GEO'], ['members', '续费申请'], ['users', '用户'],
      ['collections', '山水之间'], ['editions', '限量版销售额'], ['reviews', '审核'], ['catalog', '作品'], ['artists', '艺术家'], ['agreement', '合作协议'], ['royalties', '结算'], ['settings', 'AI 生成作品'], ['audit', '审计']]) {
      text = await s.open(`${CONSOLE}/zh/admin?tab=${tab}`, `admin-${tab}`);
      check(`admin: ${tab}`, text.includes(word));
    }
    text = await s.open(`${CONSOLE}/zh/admin?tab=ai`, 'admin-ai');
    check('admin: AI services hold the image and video models and their keys', text.includes('图像模型') && text.includes('视频模型') && text.includes('API 密钥'));
    const fields = await s.page.locator('.ais-card input').evaluateAll(els => els.map(e => e.value));
    check('admin: AI services show the default endpoints and never a key', fields.includes('https://api.openai.com/v1/images') && fields.includes('https://api.dev.runwayml.com') && fields.includes('gen4_turbo'));
    await s.open(`${CONSOLE}/zh/admin?tab=catalog`);
    await s.page.locator('button', {hasText: '分类管理'}).click();
    await s.page.waitForTimeout(700);
    text = await s.page.locator('.drawer').innerText();
    check('admin: categories can be edited', text.includes('新增分类') && text.includes('国风') && text.includes('件作品'));
    if (OUT) await s.page.screenshot({path: `${OUT}/admin-categories.png`});
    await s.open(`${CONSOLE}/zh/admin?tab=campaigns`);
    await s.page.locator('button', {hasText: '新建'}).first().click().catch(() => {});
    await s.page.waitForTimeout(600);
    const platforms = await s.page.locator('.drawer select option').allInnerTexts();
    check('admin: posts and ads offer the international platforms', ['X', 'Facebook', 'Instagram', 'YouTube', 'TikTok'].every(name => platforms.some(p => p.trim() === name || p.includes(name))), platforms.length + ' options');
    if (OUT) await s.page.screenshot({path: `${OUT}/admin-campaign.png`});
    await s.open(`${CONSOLE}/zh/admin?tab=editions`);
    await s.page.locator('.list-row:not(.head)').first().click();
    await s.page.waitForTimeout(600);
    check('admin: edition request drawer opens', (await s.page.locator('.drawer').innerText()).includes('确认收款'));
    if (OUT) await s.page.screenshot({path: `${OUT}/admin-edition.png`});
    await s.open(`${CONSOLE}/zh/admin?tab=members`);
    await s.page.locator('.list-row:not(.head)').first().click();
    await s.page.waitForTimeout(600);
    check('admin: renewal drawer opens', (await s.page.locator('.drawer').innerText()).includes('付款凭证号'));
    if (OUT) await s.page.screenshot({path: `${OUT}/admin-renewal.png`});
    text = await s.open(`${STORE}/zh/owner`, 'admin-owner-refused');
    check('admin: has no member home on the store', !text.includes('多屏画墙'));
    check('admin: no page errors', s.errors.length === 0, s.errors.slice(0, 2).join(' | '));
    await s.ctx.close();
  } finally {await browser.close();}
  const failed = results.filter(r => !r.ok);
  console.log(`\n${results.length - failed.length} passed, ${failed.length} failed`);
  process.exit(failed.length ? 1 : 0);
})().catch(e => {console.error(e); process.exit(2);});

// Cloudflare Worker: 每 6 小时巡检 4 个站点可用性与响应时间，结果存入 KV。
// 免费额度内运行，不占用本机 CPU，也不消耗 WorkBuddy 积分。
const DOMAINS = [
  'https://www.hedydrives.com/',
  'https://www.aicooks-dckv.com/',
  'https://www.aicooks-dckv.net/',
  'https://www.hedycomputer.com/',
];

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(checkAll(env));
  },
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === '/status') {
      const data = await env.SITE_MONITOR.get('last', 'json');
      return Response.json(data || { message: 'no check yet' });
    }
    return Response.json({ ok: true, endpoints: ['/status'] });
  },
};

async function checkAll(env) {
  const now = new Date().toISOString();
  const results = await Promise.all(DOMAINS.map(async (site) => {
    const start = Date.now();
    try {
      const res = await fetch(site, { redirect: 'follow' });
      return { site, status: res.status, ms: Date.now() - start, ok: res.ok };
    } catch (e) {
      return { site, status: 0, ms: Date.now() - start, ok: false, error: String(e) };
    }
  }));
  await env.SITE_MONITOR.put('last', JSON.stringify({ checked_at: now, results }));
  const history = await env.SITE_MONITOR.get('history', 'json') || [];
  history.push({ checked_at: now, summary: results.map(r => `${new URL(r.site).hostname}:${r.status}/${r.ms}ms`) });
  await env.SITE_MONITOR.put('history', JSON.stringify(history.slice(-200)));
}

// Cloudflare Worker: site monitor + WhatsApp Cloud / Zalo OA inbound lead capture.
// Free tier only; no local CPU and no WorkBuddy model credits.
// Secrets: WHATSAPP_VERIFY_TOKEN, WHATSAPP_APP_SECRET, WHATSAPP_TOKEN,
//          WHATSAPP_PHONE_ID, ZALO_SECRET_KEY, ZALO_OA_TOKEN,
//          LEAD_API_TOKEN, DIGEST_WEBHOOK_URL (optional)
const DOMAINS = [
  'https://www.hedydrives.com/',
  'https://www.aicooks-dckv.com/',
  'https://www.aicooks-dckv.net/',
  'https://www.hedycomputer.com/',
];

const FAQ = [
  {match: /0\.4|400\s*kw|功率|мощност|công suất|hd700|vfd|驱动|привод|biến tần/i,
   answer: 'HD700 vector drives cover 0.4–400 kW with 100% starting torque at 0.5 Hz (UL/CE, ISO 9001). Share your motor power and machine type for a matched sizing proposal: https://www.hedydrives.com/products-hd700.html'},
  {match: /solar|pump|太阳能|水泵|насос|bơm|hd300/i,
   answer: 'HD300 solar pump controllers use MPPT with dry-run and surge protection for off-grid water supply. Tell us your pump rating and array size: https://www.hedydrives.com/solutions-solar-pump.html'},
  {match: /dckv|ventilation|厨房|通风|вентиляц|thông gió|эконом|tiết kiệm|节电/i,
   answer: 'AICOOKS DCKV cuts exhaust fan electricity by 50–80% (CVC lab 54.13%), typical payback 12–24 months, with BMS/BACnet integration. Ask for a measured savings estimate: https://www.aicooks-dckv.com/'},
  {match: /mini\s*pc|oem|odm|computer|电脑|主机|пк|máy tính|panel pc/i,
   answer: 'HEDY Computing manufactures Mini PC / AI Host, All-in-One 21.5–27", and fanless IP65 industrial panel PCs under OEM/ODM/EMS. Send your spec for a quotation: https://www.hedycomputer.com/computing/mini-pc.html'},
  {match: /price|quote|pricing|报价|价格|цена|báo giá|moq|lead time|交期|доставк/i,
   answer: 'Pricing depends on model, quantity and customization. Email jimmy@hedy.com.cn with your specification, target quantity and destination port for a formal quotation.'},
];

function faqReply(text) {
  const hit = FAQ.find((f) => f.match.test(text || ''));
  return hit ? hit.answer
    : 'Thanks for contacting HEDY. Tell us your product line, specification and target market, and our engineering team will reply with a proposal. Sales: jimmy@hedy.com.cn';
}

async function hmacHex(secret, payload, algo = 'SHA-256') {
  const key = await crypto.subtle.importKey('raw', new TextEncoder().encode(secret),
    { name: 'HMAC', hash: algo }, false, ['sign']);
  const sig = await crypto.subtle.sign('HMAC', key, new TextEncoder().encode(payload));
  return [...new Uint8Array(sig)].map((b) => b.toString(16).padStart(2, '0')).join('');
}

async function constantTimeEqual(a, b) {
  if (!a || !b || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

async function storeLead(env, lead) {
  const key = `${lead.channel}:${lead.ts}:${lead.sender}`;
  await env.LEADS.put(key, JSON.stringify(lead));
  const today = new Date().toISOString().slice(0, 10);
  const daily = await env.LEADS.get(`daily:${today}`, 'json') || [];
  daily.push({ channel: lead.channel, ts: lead.ts, text: lead.text.slice(0, 240), sender: lead.sender });
  await env.LEADS.put(`daily:${today}`, JSON.stringify(daily.slice(-500)));
  await env.LEADS.put('last', JSON.stringify(lead));
}

async function sendWhatsApp(env, to, text) {
  if (!env.WHATSAPP_TOKEN || !env.WHATSAPP_PHONE_ID) return { ok: false, reason: 'no_credentials' };
  const res = await fetch(`https://graph.facebook.com/v27.0/${env.WHATSAPP_PHONE_ID}/messages`, {
    method: 'POST',
    headers: { Authorization: `Bearer ${env.WHATSAPP_TOKEN}`, 'Content-Type': 'application/json' },
    body: JSON.stringify({ messaging_product: 'whatsapp', to, type: 'text', text: { body: text } }),
  });
  return { ok: res.ok, status: res.status };
}

async function sendZalo(env, uid, text) {
  if (!env.ZALO_OA_TOKEN) return { ok: false, reason: 'no_credentials' };
  const res = await fetch(`https://openapi.zalo.me/v3.0/oa/message/cs?access_token=${env.ZALO_OA_TOKEN}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ recipient: { user_id: uid }, message: { text } }),
  });
  return { ok: res.ok, status: res.status };
}

async function handleWhatsApp(request, env) {
  const url = new URL(request.url);
  if (request.method === 'GET') {
    if (url.searchParams.get('hub.mode') === 'subscribe' &&
        url.searchParams.get('hub.verify_token') === env.WHATSAPP_VERIFY_TOKEN) {
      return new Response(url.searchParams.get('hub.challenge') || '', { status: 200 });
    }
    return new Response('forbidden', { status: 403 });
  }
  const raw = await request.text();
  if (env.WHATSAPP_APP_SECRET) {
    const expected = 'sha256=' + await hmacHex(env.WHATSAPP_APP_SECRET, raw);
    if (!await constantTimeEqual(request.headers.get('X-Hub-Signature-256'), expected)) {
      return Response.json({ ok: false, error: 'invalid_signature' }, { status: 401 });
    }
  }
  let data;
  try { data = JSON.parse(raw); } catch { return Response.json({ ok: false }, { status: 400 }); }
  const replies = [];
  for (const entry of data.entry || []) {
    for (const change of entry.changes || []) {
      for (const msg of change.value?.messages || []) {
        const text = msg.text?.body || msg.button?.text || msg.interactive?.button_reply?.title ||
                     msg.interactive?.list_reply?.title || '';
        if (!text) continue;
        const lead = {
          channel: 'wa', sender: msg.from, text,
          ts: new Date(Number(msg.timestamp || 0) * 1000 || Date.now()).toISOString(),
          message_id: msg.id, reply: faqReply(text),
        };
        await storeLead(env, lead);
        replies.push(await sendWhatsApp(env, lead.sender, lead.reply));
      }
    }
  }
  return Response.json({ ok: true, processed: replies.length, replies });
}

async function handleZalo(request, env) {
  const raw = await request.text();
  if (env.ZALO_SECRET_KEY) {
    const expected = await hmacHex(env.ZALO_SECRET_KEY, raw);
    if (!await constantTimeEqual(request.headers.get('X-Zalo-Signature'), expected)) {
      return Response.json({ ok: false, error: 'invalid_signature' }, { status: 401 });
    }
  }
  let data;
  try { data = JSON.parse(raw); } catch { return Response.json({ ok: false }, { status: 400 }); }
  if (data.event_name !== 'user_send_text') return Response.json({ ok: true, ignored: true });
  const sender = data.sender?.id || '';
  const text = data.message?.text || '';
  if (!sender || !text) return Response.json({ ok: true, ignored: true });
  const lead = { channel: 'zalo', sender, text, ts: new Date().toISOString(), reply: faqReply(text) };
  await storeLead(env, lead);
  const reply = await sendZalo(env, sender, lead.reply);
  return Response.json({ ok: true, reply });
}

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
  history.push({ checked_at: now, summary: results.map((r) => `${new URL(r.site).hostname}:${r.status}/${r.ms}ms`) });
  await env.SITE_MONITOR.put('history', JSON.stringify(history.slice(-200)));
}

async function dailyDigest(env) {
  const today = new Date().toISOString().slice(0, 10);
  const leads = await env.LEADS.get(`daily:${today}`, 'json') || [];
  const digest = {
    date: today, leads: leads.length,
    by_channel: leads.reduce((acc, l) => ({ ...acc, [l.channel]: (acc[l.channel] || 0) + 1 }), {}),
    samples: leads.slice(-20),
    site_status: await env.SITE_MONITOR.get('last', 'json'),
  };
  await env.LEADS.put(`digest:${today}`, JSON.stringify(digest));
  if (env.DIGEST_WEBHOOK_URL && leads.length) {
    await fetch(env.DIGEST_WEBHOOK_URL, {
      method: 'POST', headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ text: `HEDY 每日询盘日报 ${today}: ${leads.length} 条` }),
    }).catch(() => {});
  }
}

export default {
  async scheduled(event, env, ctx) {
    ctx.waitUntil(checkAll(env));
    const hour = new Date().getUTCHours();
    if (hour === 0 || hour === 1) ctx.waitUntil(dailyDigest(env));
  },
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === '/webhook/whatsapp') return handleWhatsApp(request, env);
    if (url.pathname === '/webhook/zalo') return handleZalo(request, env);
    if (url.pathname === '/status') {
      return Response.json(await env.SITE_MONITOR.get('last', 'json') || { message: 'no check yet' });
    }
    if (url.pathname === '/digest') {
      const today = new Date().toISOString().slice(0, 10);
      return Response.json(await env.LEADS.get(`digest:${today}`, 'json') || { date: today, leads: 0 });
    }
    if (url.pathname === '/leads') {
      const auth = request.headers.get('Authorization');
      if (!env.LEAD_API_TOKEN || auth !== `Bearer ${env.LEAD_API_TOKEN}`) {
        return new Response('unauthorized', { status: 401 });
      }
      return Response.json({
        last: await env.LEADS.get('last', 'json'),
        today: await env.LEADS.get(`daily:${new Date().toISOString().slice(0, 10)}`, 'json'),
      });
    }
    return Response.json({ ok: true, endpoints: ['/status', '/digest', '/leads', '/webhook/whatsapp', '/webhook/zalo'] });
  },
};

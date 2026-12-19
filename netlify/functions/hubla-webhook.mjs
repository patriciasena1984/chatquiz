/**
 * Recebe os avisos de VENDA e REEMBOLSO da Hubla (Kit Rotina Segura do Idoso),
 * grava na tabela kit_vendas e liga cada venda ao lead do quiz.
 *
 * Como a venda é ligada ao lead (nesta ordem):
 *   1) utm_term do checkout = lead_ref que o quiz coloca no link do Kit;
 *   2) e-mail do comprador = e-mail do lead;
 *   3) WhatsApp do comprador = WhatsApp do lead.
 *
 * Segurança: a Hubla manda o token da integração no header x-hubla-token (não
 * assina o corpo). Comparamos em tempo constante com HUBLA_WEBHOOK_TOKEN.
 *
 * Regras da Hubla respeitadas: responder 2xx rápido; só 5xx é reenviado (4xx
 * não); ordem de chegada não é garantida (reembolso nunca é desfeito por um
 * "pago" atrasado); o mesmo aviso pode chegar mais de uma vez (upsert por fatura).
 *
 * Env: HUBLA_WEBHOOK_TOKEN, SUPABASE_DIAG_URL, SUPABASE_DIAG_SERVICE.
 */
import { timingSafeEqual } from 'node:crypto';

const T_VENDAS = 'kit_vendas';
const T_LEADS = 'diag_instagram_leads';

export default async (req) => {
  if (req.method !== 'POST') return json({ error: 'Method not allowed' }, 405);

  const TOKEN = process.env.HUBLA_WEBHOOK_TOKEN;
  const URL_DB = (process.env.SUPABASE_DIAG_URL || '').replace(/\/+$/, '');
  const KEY = process.env.SUPABASE_DIAG_SERVICE;
  // sem configuração: 503 pra Hubla tentar de novo depois (4xx não é reenviado)
  if (!TOKEN || !URL_DB || !KEY) return json({ error: 'not configured' }, 503);

  if (!tokenOk(req.headers.get('x-hubla-token'), TOKEN)) return json({ error: 'unauthorized' }, 401);

  let body;
  try { body = await req.json(); } catch { return json({ error: 'invalid json' }, 400); }

  const parsed = interpretar(body);
  if (!parsed) return json({ ok: true, ignored: String(body && body.type) });
  parsed.sandbox = req.headers.get('x-hubla-sandbox') === 'true';

  try {
    const db = (path, init = {}) => fetch(`${URL_DB}/rest/v1/${path}`, {
      ...init,
      headers: { apikey: KEY, Authorization: `Bearer ${KEY}`, 'Content-Type': 'application/json', ...(init.headers || {}) },
    });

    // linha existente: não perde a ligação com o lead nem desfaz reembolso
    const r0 = await db(`${T_VENDAS}?invoice_id=eq.${encodeURIComponent(parsed.invoice_id)}&select=*`);
    if (!r0.ok) throw new Error('read vendas ' + r0.status);
    const atual = (await r0.json())[0] || null;

    const row = { ...parsed };
    if (atual) {
      if (atual.status === 'refunded') row.status = 'refunded';
      row.pago_em = atual.pago_em || row.pago_em;
      row.reembolsado_em = atual.reembolsado_em || row.reembolsado_em;
      row.lead_ref = atual.lead_ref; row.ligado_por = atual.ligado_por;
    }
    if (!row.lead_ref) Object.assign(row, await ligarAoLead(db, row));
    row.atualizado_em = new Date().toISOString();

    const r1 = await db(`${T_VENDAS}?on_conflict=invoice_id`, {
      method: 'POST',
      headers: { Prefer: 'resolution=merge-duplicates,return=minimal' },
      body: JSON.stringify(row),
    });
    if (!r1.ok) throw new Error('upsert vendas ' + r1.status + ' ' + (await r1.text()).slice(0, 200));
    return json({ ok: true, status: row.status, ligado: row.ligado_por || null });
  } catch (err) {
    console.error('hubla-webhook error:', err && err.message);
    return json({ error: 'temporary failure' }, 503);
  }
};

function tokenOk(recebido, esperado) {
  const a = Buffer.from(String(recebido || ''));
  const b = Buffer.from(String(esperado));
  return a.length === b.length && timingSafeEqual(a, b);
}

/* devolve null se o evento não interessa; senão a linha da venda (sem lead ainda) */
function interpretar(body) {
  const type = body && body.type;
  const ev = body && body.event;
  const inv = ev && ev.invoice;
  if (!inv || !inv.id) return null;

  let status = null;
  if (type === 'invoice.payment_succeeded') status = 'paid';
  else if (type === 'invoice.refunded') status = 'refunded';
  else if (type === 'invoice.status_updated') {
    if (inv.status === 'paid') status = 'paid';
    else if (inv.status === 'refunded') status = 'refunded';
  }
  if (!status) return null;

  const txt = (v, max = 200) => String(v ?? '').slice(0, max);
  const quando = (st) => {
    const e = Array.isArray(inv.statusAt) ? inv.statusAt.find((x) => x && x.status === st) : null;
    return (e && e.when) || null;
  };
  const u = (inv.paymentSession && inv.paymentSession.utm) || {};
  const user = ev.user || inv.payer || {};
  const total = inv.amount && Number.isFinite(inv.amount.totalCents) ? inv.amount.totalCents : null;
  const agora = new Date().toISOString();
  const tel = String(user.phone || '').replace(/\D/g, '');

  return {
    invoice_id: txt(inv.parentInvoiceId || inv.id, 80),
    pedido_id: txt(inv.orderId, 80),
    status,
    produto_id: txt(ev.product && ev.product.id, 80),
    produto_nome: txt(ev.product && ev.product.name, 160),
    valor_cents: total,
    metodo: txt(inv.paymentMethod, 30),
    parcelas: Number.isFinite(inv.installments) ? inv.installments : null,
    comprador_nome: txt([user.firstName, user.lastName].filter(Boolean).join(' '), 160),
    comprador_email: txt(user.email, 200).toLowerCase(),
    comprador_whatsapp: tel ? `+${tel}` : '',
    utm_source: txt(u.source), utm_medium: txt(u.medium), utm_campaign: txt(u.campaign),
    utm_content: txt(u.content), utm_term: txt(u.term),
    lead_ref: '', ligado_por: '',
    pago_em: status === 'paid' ? (quando('paid') || inv.saleDate || agora) : quando('paid'),
    reembolsado_em: status === 'refunded' ? (quando('refunded') || agora) : null,
  };
}

async function ligarAoLead(db, v) {
  const buscar = async (filtro) => {
    const r = await db(`${T_LEADS}?${filtro}&select=lead_ref&order=created_at.desc&limit=1`);
    if (!r.ok) return '';
    const l = await r.json();
    return (l[0] && l[0].lead_ref) || '';
  };
  const enc = encodeURIComponent;
  if (v.utm_term) { const r = await buscar(`lead_ref=eq.${enc(v.utm_term)}`); if (r) return { lead_ref: r, ligado_por: 'utm_term' }; }
  if (v.comprador_email) { const r = await buscar(`email=eq.${enc(v.comprador_email)}`); if (r) return { lead_ref: r, ligado_por: 'email' }; }
  if (v.comprador_whatsapp) { const r = await buscar(`whatsapp=eq.${enc(v.comprador_whatsapp)}`); if (r) return { lead_ref: r, ligado_por: 'whatsapp' }; }
  return { lead_ref: '', ligado_por: '' };
}

function json(data, status = 200) {
  return new Response(JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } });
}

export const config = { path: '/api/hubla-webhook' };

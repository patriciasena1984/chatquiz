#!/usr/bin/env python3
"""Lista semanal de follow-up: leads que investem R$ 7.001+ por mês e NÃO agendaram.

Lê o Supabase com a chave do .env (nunca imprime a chave), pega os leads dos
últimos 8 dias e gera uma página HTML com um botão de WhatsApp já com a mensagem
pronta (mensagem 1 até 2 dias após o quiz; mensagem 2 a partir do 3º dia).

Os dados dos leads ficam SÓ no arquivo gerado (pasta Documentos), nunca no repositório.
Uso: python3 scripts/lista_followup.py
"""
import html, json, os, re, sys, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SAIDA = os.path.expanduser('~/Documents/Follow-up ChatQuiz')
BRT = timezone(timedelta(hours=-3))
JANELA_DIAS = 8
FAIXAS_ALTAS = ['De R$ 7.001 a R$ 15.000', 'Acima de R$ 15.000']
CALENDLY = 'https://calendly.com/pattryciasena/30min'
KIT = 'https://pay.hubla.com.br/3ssc5rALfjYnPtPZi9ql?utm_source=whatsapp&utm_medium=followup&utm_campaign=scanner'

def ler_env():
    env = {}
    with open(os.path.join(RAIZ, '.env')) as f:
        for l in f:
            if '=' in l and not l.lstrip().startswith('#'):
                k, v = l.strip().split('=', 1)
                env[k] = v.strip().strip('"').strip("'")
    return env

def parse_dt(s):
    s = re.sub(r'(\.\d+)', lambda m: '.' + m.group(1)[1:].ljust(6, '0')[:6], s.replace('Z', '+00:00'))
    return datetime.fromisoformat(s)

def buscar(env):
    desde = (datetime.now(timezone.utc) - timedelta(days=JANELA_DIAS)).strftime('%Y-%m-%dT%H:%M:%SZ')
    faixas = ','.join('"%s"' % f for f in FAIXAS_ALTAS)
    qs = urllib.parse.urlencode({
        'select': 'lead_ref,email,nome,whatsapp,created_at,classificacao,pilares_prioritarios,urgencia,parentesco,investimento_mensal,lead_score',
        'investimento_mensal': 'in.(%s)' % faixas,
        'agendado': 'eq.false',
        'created_at': 'gte.' + desde,
        'classificacao': 'neq.',
        'order': 'created_at.desc',
        'limit': '500',
    }, quote_via=urllib.parse.quote)
    req = urllib.request.Request(
        env['SUPABASE_DIAG_URL'].rstrip('/') + '/rest/v1/diag_instagram_leads?' + qs,
        headers={'apikey': env['SUPABASE_DIAG_SERVICE'], 'Authorization': 'Bearer ' + env['SUPABASE_DIAG_SERVICE']})
    return json.load(urllib.request.urlopen(req, timeout=30))

def compradores(env):
    """Quem já comprou o Kit (tabela kit_vendas, preenchida pelo webhook da Hubla).
    Se a tabela ainda não existe, devolve vazio e a lista sai sem esse filtro."""
    refs, emails, fones = set(), set(), set()
    try:
        qs = urllib.parse.urlencode({'select': 'lead_ref,comprador_email,comprador_whatsapp',
                                     'status': 'eq.paid', 'sandbox': 'eq.false', 'limit': '1000'})
        req = urllib.request.Request(
            env['SUPABASE_DIAG_URL'].rstrip('/') + '/rest/v1/kit_vendas?' + qs,
            headers={'apikey': env['SUPABASE_DIAG_SERVICE'], 'Authorization': 'Bearer ' + env['SUPABASE_DIAG_SERVICE']})
        for v in json.load(urllib.request.urlopen(req, timeout=30)):
            if v.get('lead_ref'): refs.add(v['lead_ref'])
            if v.get('comprador_email'): emails.add(v['comprador_email'].lower())
            if v.get('comprador_whatsapp'): fones.add(re.sub(r'\D', '', v['comprador_whatsapp']))
    except Exception:
        pass
    return refs, emails, fones

def msg1(nome, pilar):
    return (f"Oi, {nome}! Aqui é a Patrícia 💛\n"
            f"Vi que você fez o Scanner do Envelhecimento e que o ponto que mais pesou foi {pilar}. "
            "Pelo que você me contou, sua família já cuida com bastante estrutura, e eu queria te conhecer "
            "numa conversa gratuita: entender a fundo a rotina do seu familiar e já te trazer prioridades específicas.\n"
            "Eu reservo o horário só pra você, então marque se puder comparecer 🙏\n"
            f"Escolha o melhor horário aqui: {CALENDLY}\n"
            "Se preferir, me responda por aqui que eu te ajudo a encontrar um horário.")

def msg2(nome):
    return (f"Oi, {nome}, tudo bem? Passando pra você não ficar sem um próximo passo.\n"
            "Se a conversa não for o momento, o Kit Rotina Segura do Idoso ajuda a tirar a rotina da cabeça de uma pessoa só "
            "e colocar no papel: quem faz, quando faz, o que observar e a quem recorrer quando algo muda. "
            "São 5 PDFs e 4 aulas curtas, R$ 47 em pagamento único, com 7 dias de garantia.\n"
            f"{KIT}\n"
            "Qualquer dúvida, é só me chamar 💛")

def main():
    env = ler_env()
    leads = buscar(env)
    c_refs, c_emails, c_fones = compradores(env)
    agora = datetime.now(BRT)
    linhas, n1, n2 = [], 0, 0
    for x in leads:
        tel = re.sub(r'\D', '', x.get('whatsapp') or '')
        if not tel:
            continue
        if x.get('lead_ref') in c_refs or (x.get('email') or '').lower() in c_emails or tel in c_fones:
            continue  # já comprou o Kit
        nome = (x.get('nome') or '').strip().split(' ')[0].capitalize() or 'tudo bem'
        pilar = ((x.get('pilares_prioritarios') or '').split(' | ')[0] or 'a rotina').strip()
        dias = (agora - parse_dt(x['created_at']).astimezone(BRT)).days
        etapa = 1 if dias < 3 else 2
        n1, n2 = n1 + (etapa == 1), n2 + (etapa == 2)
        texto = msg1(nome, pilar) if etapa == 1 else msg2(nome)
        link = 'https://wa.me/%s?text=%s' % (tel, urllib.parse.quote(texto))
        linhas.append(
            '<tr><td><b>%s</b><br><small>%s</small></td><td>%s</td><td>%s<br><small>%s · %s</small></td>'
            '<td>há %d dia(s)</td><td>Mensagem %d</td><td><a class="b" href="%s" target="_blank" rel="noopener">Abrir no WhatsApp</a></td></tr>' % (
                html.escape(x.get('nome') or ''), html.escape(x.get('parentesco') or ''),
                html.escape(x.get('investimento_mensal') or ''), html.escape(x.get('classificacao') or ''),
                html.escape(pilar), html.escape(x.get('urgencia') or ''), dias, etapa, html.escape(link, quote=True)))
    corpo = ''.join(linhas) if linhas else '<tr><td colspan="6">Nenhum lead qualificado sem agendamento nos últimos %d dias 🎉</td></tr>' % JANELA_DIAS
    pagina = f"""<!doctype html><html lang="pt-BR"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Follow-up ChatQuiz · {agora:%d/%m/%Y}</title>
<style>body{{font-family:system-ui,sans-serif;margin:24px;color:#24291f;background:#faf8f3}}h1{{font-size:22px;margin:0 0 4px}}
p{{margin:4px 0 16px;color:#5b6354}}table{{border-collapse:collapse;width:100%;background:#fff}}th,td{{border:1px solid #e5e0d3;padding:10px;text-align:left;vertical-align:top;font-size:14px}}
th{{background:#1c3a2c;color:#fff}}small{{color:#6b6f63}}.b{{display:inline-block;background:#25d366;color:#fff;padding:8px 12px;border-radius:8px;text-decoration:none;font-weight:700;white-space:nowrap}}</style>
<h1>Follow-up: leads de R$ 7.001+ que não agendaram</h1>
<p>Gerado em {agora:%d/%m/%Y %H:%M} · {len(linhas)} lead(s): {n1} para a mensagem 1 (até 2 dias do quiz) e {n2} para a mensagem 2 (3 dias ou mais). Não envie a mensagem 2 a quem respondeu "não" ou falou de urgência clínica, queda ou luto.</p>
<table><tr><th>Lead</th><th>Investimento</th><th>Resultado / pilar / urgência</th><th>Quiz</th><th>Mensagem</th><th></th></tr>{corpo}</table></html>"""
    os.makedirs(SAIDA, exist_ok=True)
    caminho = os.path.join(SAIDA, 'lista-%s.html' % agora.strftime('%Y-%m-%d'))
    with open(caminho, 'w', encoding='utf-8') as f:
        f.write(pagina)
    print('leads: %d (mensagem 1: %d, mensagem 2: %d)' % (len(linhas), n1, n2))
    print('arquivo: ' + caminho)

if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        print('erro: %s' % type(e).__name__, file=sys.stderr); sys.exit(1)

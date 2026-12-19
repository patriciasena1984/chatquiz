-- ================================================================
-- DIAGNÓSTICO INSTAGRAM — tabela própria do funil (Core Audience)
-- Cole este script inteiro no Supabase: painel → SQL Editor → Run.
--
-- SEGURO POR DESENHO:
--  • Só CRIA coisas novas (tabela diag_instagram_leads + policies dela).
--  • NÃO altera, não lê e não toca em NENHUMA tabela existente.
--  • RLS ligado: a chave `anon` só consegue INSERIR/ATUALIZAR nesta
--    tabela — nunca ler, nunca apagar, nunca acessar outras tabelas.
--    (Você lê normalmente pelo painel/Table Editor.)
-- ================================================================

create table if not exists public.diag_instagram_leads (
  id              bigint generated always as identity primary key,
  lead_ref        text not null unique,            -- id estável do lead (gerado no funil)
  status          text not null default 'parcial', -- parcial | contato | completo | agendado
  origem          text not null default 'diagnostico-instagram',

  -- contato
  nome            text not null default '',
  email           text not null default '',
  whatsapp        text not null default '',        -- E.164 (+55...)
  uf              text not null default '',

  -- respostas do funil
  instagram       text not null default '',
  nicho           text not null default '',
  nicho_detectado text not null default '',
  seguidores      text not null default '',
  dificuldade     text not null default '',
  renda           text not null default '',
  lead_score      int,
  qualificado     boolean,

  -- agendamento
  call_track      text not null default '',        -- premium | padrao
  vendedor        text not null default '',        -- closer sorteado
  agendado        boolean not null default false,
  agendamento_em  timestamptz,
  booking_uid     text not null default '',
  video_url       text not null default '',

  -- dados do perfil (scraping)
  ig_full_name    text not null default '',
  ig_bio          text not null default '',
  ig_pic_url      text not null default '',
  ig_followers    int,
  ig_following    int,
  ig_posts        int,
  ig_business     boolean,
  ig_categoria    text not null default '',
  ig_link_bio     text not null default '',
  ig_verificado   boolean,

  -- reel analisado
  reel_url        text not null default '',
  reel_caption    text not null default '',
  reel_views      bigint,
  reel_likes      int,
  reel_comments   int,
  reel_transcript text not null default '',

  created_at      timestamptz not null default now(),
  updated_at      timestamptz not null default now()
);

alter table public.diag_instagram_leads enable row level security;

-- a chave anon escreve (upsert do funil), mas NUNCA lê nem apaga
drop policy if exists diag_leads_insert on public.diag_instagram_leads;
create policy diag_leads_insert on public.diag_instagram_leads
  for insert to anon with check (true);

drop policy if exists diag_leads_update on public.diag_instagram_leads;
create policy diag_leads_update on public.diag_instagram_leads
  for update to anon using (true) with check (true);

-- updated_at automático a cada atualização
create or replace function public.diag_touch_updated_at()
returns trigger language plpgsql as $$
begin
  new.updated_at = now();
  return new;
end $$;

drop trigger if exists diag_touch on public.diag_instagram_leads;
create trigger diag_touch before update on public.diag_instagram_leads
  for each row execute function public.diag_touch_updated_at();

create index if not exists diag_leads_created_idx on public.diag_instagram_leads (created_at desc);
create index if not exists diag_leads_status_idx  on public.diag_instagram_leads (status);
create index if not exists diag_leads_agendado_idx on public.diag_instagram_leads (agendado) where agendado;

-- ================================================================
-- SCANNER DO ENVELHECIMENTO — colunas do novo funil (Programa Cuidado
-- Seguro), adicionadas na MESMA tabela (nome interno ficou como estava;
-- é só um detalhe de implementação, invisível pro usuário final).
-- SEGURO: só ADICIONA colunas novas, nada é removido ou alterado.
-- ================================================================
alter table public.diag_instagram_leads
  add column if not exists respostas             jsonb,                  -- {q1:{letra,pontos}, ...} das 10 perguntas ponderadas
  add column if not exists classificacao          text not null default '', -- faixa do resultado (0-5/6-12/13-19/20-28)
  add column if not exists pilares_prioritarios   text not null default '', -- os 3 pilares mais afetados, separados por ' | '
  add column if not exists parentesco             text not null default '',
  add column if not exists investimento_mensal    text not null default '',
  add column if not exists quem_cuida             text not null default '',
  add column if not exists maior_preocupacao      text not null default '',
  add column if not exists urgencia               text not null default '';

create index if not exists diag_leads_classificacao_idx on public.diag_instagram_leads (classificacao);

-- ================================================================
-- CORREÇÃO: colunas de UTM/atribuição que o save-lead.mjs sempre tentou
-- gravar mas nunca existiram na tabela original (bug de origem do
-- template — todo salvamento de lead falhava em silêncio até isso ser
-- corrigido em 2026-09-19, com PGRST204 "column not found").
-- ================================================================
alter table public.diag_instagram_leads
  add column if not exists utm_source   text not null default '',
  add column if not exists utm_medium   text not null default '',
  add column if not exists utm_campaign text not null default '',
  add column if not exists utm_content  text not null default '',
  add column if not exists utm_term     text not null default '',
  add column if not exists fbclid       text not null default '',
  add column if not exists referrer     text not null default '';

-- ================================================================
-- RASTREIO DE CLIQUE NOS CTAs FINAIS (Painel R$47 / WhatsApp) — o
-- checkout do Painel é externo (onprofit.com.br) e não avisa de volta
-- se a venda aconteceu; isso pelo menos mostra intenção de compra.
-- ================================================================
alter table public.diag_instagram_leads
  add column if not exists painel_click    boolean not null default false,
  add column if not exists painel_click_em timestamptz,
  add column if not exists whats_click     boolean not null default false,
  add column if not exists whats_click_em  timestamptz;

-- ================================================================
-- VENDAS DO KIT ROTINA SEGURA DO IDOSO (webhook da Hubla)
-- Uma linha por venda (fatura). Ligada ao lead do quiz por lead_ref
-- (utm_term do checkout → e-mail → WhatsApp). Só o backend (service_role)
-- lê e grava: RLS ligado e nenhuma policy pública.
-- ================================================================
create table if not exists public.kit_vendas (
  invoice_id          text primary key,
  pedido_id           text not null default '',
  status              text not null default 'paid',      -- paid | refunded
  produto_id          text not null default '',
  produto_nome        text not null default '',
  valor_cents         integer,
  metodo              text not null default '',
  parcelas            integer,
  comprador_nome      text not null default '',
  comprador_email     text not null default '',
  comprador_whatsapp  text not null default '',
  lead_ref            text not null default '',
  ligado_por          text not null default '',          -- utm_term | email | whatsapp | ''
  utm_source          text not null default '',
  utm_medium          text not null default '',
  utm_campaign        text not null default '',
  utm_content         text not null default '',
  utm_term            text not null default '',
  pago_em             timestamptz,
  reembolsado_em      timestamptz,
  sandbox             boolean not null default false,    -- true = evento de teste da Hubla
  recebido_em         timestamptz not null default now(),
  atualizado_em       timestamptz not null default now()
);
create index if not exists kit_vendas_lead_ref_idx on public.kit_vendas (lead_ref);
alter table public.kit_vendas enable row level security;

// Partes comuns às páginas: tema, API, formatação, ícones, linha do tempo e painel do gargalo.

// ------------------------------------------------------------------ tema

const CHAVE_TEMA = "supervisorio.tema";

function lerTema() {
  const daUrl = new URLSearchParams(location.search).get("tema");  // ?tema=claro fixa o tema de uma TV
  if (daUrl === "claro" || daUrl === "escuro") return daUrl;
  try { return localStorage.getItem(CHAVE_TEMA) === "claro" ? "claro" : "escuro"; } catch { return "escuro"; }
}

export function iniciarTema() {
  const botao = document.querySelector(".botao-tema");
  const aplicar = (tema) => {
    document.documentElement.dataset.tema = tema;
    if (!botao) return;
    const proximo = tema === "escuro" ? "claro" : "escuro";
    botao.setAttribute("aria-label", `Mudar para tema ${proximo}`);
    botao.title = `Tema ${proximo}`;
    botao.innerHTML = icone(tema === "escuro" ? "sol" : "lua");
  };
  aplicar(lerTema());
  botao?.addEventListener("click", () => {
    const novo = document.documentElement.dataset.tema === "escuro" ? "claro" : "escuro";
    try { localStorage.setItem(CHAVE_TEMA, novo); } catch { /* sem armazenamento: só nesta visita */ }
    aplicar(novo);
  });
}

// ------------------------------------------------------------------ API

export class ErroApi extends Error {
  constructor(status, mensagem) { super(mensagem); this.status = status; }
}

export async function api(caminho, parametros = {}) {
  const url = new URL(caminho, location.origin);
  for (const [k, v] of Object.entries(parametros)) if (v != null) url.searchParams.set(k, v);
  const controle = new AbortController();
  const limite = setTimeout(() => controle.abort(), 4000);
  let resp;
  try {
    resp = await fetch(url, { signal: controle.signal, cache: "no-store" });
  } catch {
    throw new ErroApi(0, "Sem conexão com o servidor do supervisório.");
  } finally {
    clearTimeout(limite);
  }
  if (!resp.ok) {
    let detalhe = resp.statusText;
    try { detalhe = (await resp.json()).detail ?? detalhe; } catch { /* corpo não é JSON */ }
    throw new ErroApi(resp.status, detalhe);
  }
  return resp.json();
}

/** Repete `tarefa` a cada `ms`, sem sobrepor chamadas e pausando com a aba escondida. */
export function repetir(tarefa, ms) {
  let timer;
  const rodar = async () => {
    clearTimeout(timer);
    if (!document.hidden) {
      try { await tarefa(); } catch (e) { console.error(e); }
    }
    timer = setTimeout(rodar, ms);
  };
  document.addEventListener("visibilitychange", () => { if (!document.hidden) rodar(); });
  rodar();
  return { agora: rodar };
}

// ------------------------------------------------------------------ configuração (estados, nomes)

export async function carregarConfig() {
  const c = await api("/api/config");
  c.estadoPorId = Object.fromEntries(c.estados.map((e) => [e.id, e]));
  c.nomePorEndereco = Object.fromEntries(c.maquinas.map((m) => [m.endereco, m.nome]));
  return c;
}

export const ORDEM_ESTADOS = ["PRODUZINDO", "FALHA", "EMERGENCIA", "DESLIGADA", "PARADA_NAO_JUSTIFICADA",
  "BLOQUEADA", "AGUARDANDO", "SEM_COMUNICACAO"];

export const ICONE_ESTADO = {
  PRODUZINDO: "produzindo", FALHA: "falha", EMERGENCIA: "emergencia", DESLIGADA: "desligada",
  PARADA_NAO_JUSTIFICADA: "interrogacao", BLOQUEADA: "bloqueada", AGUARDANDO: "aguardando",
  SEM_COMUNICACAO: "semcom",
};

// ------------------------------------------------------------------ formatação (pt-BR)

const inteiro = new Intl.NumberFormat("pt-BR", { maximumFractionDigits: 0 });
const umaCasa = new Intl.NumberFormat("pt-BR", { minimumFractionDigits: 1, maximumFractionDigits: 1 });

export const fmtInt = (n) => (n == null ? "—" : inteiro.format(n));
export const fmtPct = (n) => (n == null ? "—" : `${umaCasa.format(n)}%`);

export function fmtDuracao(s) {
  if (s == null) return "—";
  s = Math.max(0, Math.round(s));
  if (s < 60) return `${s} s`;
  if (s < 3600) return `${Math.floor(s / 60)} min ${String(s % 60).padStart(2, "0")} s`;
  const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60);
  return `${h} h ${String(m).padStart(2, "0")} min`;
}

const hora = new Intl.DateTimeFormat("pt-BR", { hour: "2-digit", minute: "2-digit", second: "2-digit" });
const horaCurta = new Intl.DateTimeFormat("pt-BR", { hour: "2-digit", minute: "2-digit" });
const dataHora = new Intl.DateTimeFormat("pt-BR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
export const fmtHora = (ts) => (ts == null ? "—" : hora.format(ts * 1000));
export const fmtHoraCurta = (ts) => horaCurta.format(ts * 1000);
export const fmtDataHora = (ts) => dataHora.format(ts * 1000);

export function escapar(texto) {
  return String(texto).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

// ------------------------------------------------------------------ ícones (traço, 24x24)

const CAMINHOS = {
  produzindo: '<path d="M7 4.5v15l12.5-7.5z"/>',
  falha: '<path d="M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z"/><path d="M12 9v4"/><path d="M12 17h.01"/>',
  emergencia: '<path d="M7.9 2h8.2L22 7.9v8.2L16.1 22H7.9L2 16.1V7.9z"/><path d="m15 9-6 6"/><path d="m9 9 6 6"/>',
  desligada: '<path d="M18.4 6.6a9 9 0 1 1-12.8 0"/><path d="M12 2v10"/>',
  interrogacao: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3"/><path d="M12 17h.01"/>',
  bloqueada: '<path d="M3 12h12"/><path d="m11 7 5 5-5 5"/><path d="M20 4v16"/>',
  aguardando: '<path d="M6 2h12"/><path d="M6 22h12"/><path d="M7 2v4l5 6 5-6V2"/><path d="M7 22v-4l5-6 5 6v4"/>',
  semcom: '<path d="m2 2 20 20"/><path d="M8.5 16.4a5 5 0 0 1 7 0"/><path d="M2 8.8a15 15 0 0 1 4.2-2.6"/><path d="M10.7 5.1A15 15 0 0 1 22 8.8"/><path d="M5 12.8a10 10 0 0 1 5.2-2.7"/><path d="M12 20h.01"/>',
  ok: '<path d="M20 6 9 17l-5-5"/>',
  alerta: '<circle cx="12" cy="12" r="10"/><path d="M12 8v4"/><path d="M12 16h.01"/>',
  traco: '<path d="M5 12h14"/>',
  sol: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2"/><path d="M12 20v2"/><path d="m4.9 4.9 1.4 1.4"/><path d="m17.7 17.7 1.4 1.4"/><path d="M2 12h2"/><path d="M20 12h2"/><path d="m6.3 17.7-1.4 1.4"/><path d="m19.1 4.9-1.4 1.4"/>',
  lua: '<path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8z"/>',
  alvo: '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><path d="M12 1v4"/><path d="M12 19v4"/><path d="M1 12h4"/><path d="M19 12h4"/>',
};

export function icone(nome) {
  return `<svg class="icone" viewBox="0 0 24 24" aria-hidden="true" focusable="false">${CAMINHOS[nome] ?? ""}</svg>`;
}

// ------------------------------------------------------------------ indicador "ao vivo"

export function atualizarVivo(atual, erro) {
  const el = document.querySelector(".vivo");
  if (!el) return;
  const texto = el.querySelector(".vivo-texto"), quando = el.querySelector(".num");
  if (erro) {
    el.dataset.situacao = "erro";
    texto.textContent = erro.status === 503 ? "Aguardando coletor" : "Servidor fora do ar";
    quando.textContent = "";
    return;
  }
  el.dataset.situacao = atual.coletor_ativo ? "ok" : "velho";
  texto.textContent = atual.coletor_ativo ? "Ao vivo" : "Dados parados";
  quando.textContent = fmtHora(atual.ultima_leitura);
}

// ------------------------------------------------------------------ linha do tempo

export function legenda(config) {
  return `<ul class="legenda" aria-label="Legenda dos estados">${ORDEM_ESTADOS.map((id) => {
    const e = config.estadoPorId[id];
    return `<li><span class="amostra" data-cat="${e.categoria}" data-estado="${id}"></span>${escapar(e.rotulo)}</li>`;
  }).join("")}</ul>`;
}

/** Desenha a linha do tempo (dados de /api/linha-do-tempo) dentro de `alvo`. */
export function desenharLinhaDoTempo(alvo, dados, config) {
  const { inicio, fim } = dados;
  const largura = fim - inicio;
  const trechos = [];
  let linhas = "";
  for (const m of config.maquinas) {
    const segs = dados.maquinas[m.endereco] ?? [];
    const html = segs.map(([a, b, estado, codigo]) => {
      const e = config.estadoPorId[estado];
      const i = trechos.push({ m, a, b, e, codigo }) - 1;
      const esq = ((a - inicio) / largura) * 100, larg = ((b - a) / largura) * 100;
      return `<div class="seg" data-i="${i}" data-cat="${e.categoria}" data-estado="${estado}" style="left:${esq.toFixed(3)}%;width:${Math.max(larg, 0.08).toFixed(3)}%"></div>`;
    }).join("");
    linhas += `<div class="tempo-rotulo" title="${escapar(m.nome)}"><span class="num">M${m.endereco}</span><span class="nome">${escapar(m.nome)}</span></div>
      <div class="tempo-faixa" role="img" aria-label="Estados de M${m.endereco} ${escapar(m.nome)} no período">${html}</div>`;
  }
  const marcas = [0, 0.25, 0.5, 0.75, 1].map((f) => {
    const ts = inicio + f * largura;
    const rotulo = largura > 86400 ? fmtDataHora(ts) : fmtHoraCurta(ts);
    return `<span class="num" style="left:${f * 100}%">${rotulo}</span>`;
  }).join("");
  const vazio = trechos.length === 0 ? `<p class="tempo-vazio">Sem leituras neste período.</p>` : "";
  alvo.innerHTML = `<div class="tempo">${linhas}<div class="tempo-eixo">${marcas}</div>${vazio}</div>${legenda(config)}`;
  ligarDica(alvo, trechos, config);
}

function ligarDica(alvo, trechos, config) {
  let dica = document.querySelector(".dica");
  if (!dica) {
    dica = document.createElement("div");
    dica.className = "dica";
    dica.hidden = true;
    document.body.append(dica);
  }
  alvo.onmousemove = (ev) => {
    const seg = ev.target.closest(".seg");
    if (!seg) { dica.hidden = true; return; }
    const t = trechos[Number(seg.dataset.i)];
    const falha = t.codigo ? ` · ${t.codigo}: ${escapar(config.codigos_falha[t.codigo] ?? "?")}` : "";
    dica.dataset.cat = t.e.categoria;
    dica.innerHTML = `M${t.m.endereco} ${escapar(t.m.nome)}<br><strong>${escapar(t.e.rotulo)}</strong>${falha}<br>
      <span class="num">${fmtHora(t.a)} – ${fmtHora(t.b)}</span> (${fmtDuracao(t.b - t.a)})`;
    dica.hidden = false;
    const x = Math.min(ev.clientX + 14, innerWidth - dica.offsetWidth - 8);
    dica.style.left = `${x}px`;
    dica.style.top = `${ev.clientY + 16}px`;
  };
  alvo.onmouseleave = () => { dica.hidden = true; };
}

// ------------------------------------------------------------------ painel do gargalo

export function desenharGargalo(alvo, resumo, config) {
  const g = resumo.gargalo;
  if (g.endereco == null) {
    alvo.innerHTML = `<p class="gargalo-nome">Calculando…</p>
      <p class="gargalo-ativo">O gargalo precisa de pelo menos 1 minuto de observação de cada máquina no período.</p>${metodo()}`;
    return;
  }
  const nome = config.nomePorEndereco[g.endereco];
  const veredito = g.confirmado
    ? `${icone("ok")} Confirmado pelo padrão da linha`
    : `${icone("alerta")} Ainda não confirmado pelo padrão`;
  const pct0 = (v) => `${Math.round(v)}%`;
  const linhaEvidencia = (ev) => {
    const valores = ev.posicao === "antes"
      ? `<b>${pct0(ev.bloqueada_pct)}</b> bloq. · ${pct0(ev.aguardando_pct)} aguard.`
      : `<b>${pct0(ev.aguardando_pct)}</b> aguard. · ${pct0(ev.bloqueada_pct)} bloq.`;
    const simbolo = ev.confirma === null ? "traco" : ev.confirma ? "ok" : "alerta";
    const leitura = ev.confirma === null ? "sem dados" : ev.confirma ? "confirma" : "não confirma";
    return `<li class="evidencia" data-confirma="${ev.confirma}">${icone(simbolo)}
      <span class="evid-nome"><span class="num">M${ev.endereco}</span> ${escapar(ev.nome)}<span class="so-leitor">, ${leitura}</span></span>
      <span class="valores">${ev.confirma === null ? "sem dados" : valores}</span></li>`;
  };
  const grupo = (lado, titulo) => {
    const itens = g.evidencias.filter((ev) => ev.posicao === lado);
    return itens.length ? `<p class="evid-grupo">${titulo}</p><ul class="evidencias">${itens.map(linhaEvidencia).join("")}</ul>` : "";
  };
  const evid = grupo("antes", "Antes dele: devem ficar mais <b>bloqueadas</b>")
    + grupo("depois", "Depois dele: devem ficar mais <b>aguardando peça</b>");
  const segundo = g.segundo
    ? `2º lugar: M${g.segundo.endereco} ${escapar(config.nomePorEndereco[g.segundo.endereco])}, <span class="num">${fmtPct(g.segundo.ativo_pct)}</span> ativa`
    : "";
  alvo.innerHTML = `
    <p class="gargalo-nome"><span class="num">M${g.endereco}</span>${escapar(nome)}</p>
    <p class="gargalo-ativo"><strong>${fmtPct(g.ativo_pct)}</strong> do tempo ativa (produzindo + falha)</p>
    <p class="gargalo-veredito" data-confirmado="${g.confirmado}">${veredito}</p>
    ${evid}
    <p class="gargalo-rodape">${segundo}</p>${metodo()}`;
}

function metodo() {
  return `<p class="metodo">Gargalo é a máquina que passa mais tempo ativa. As de antes acumulam peça e
    ficam bloqueadas; as de depois ficam sem peça, aguardando.</p>`;
}

/** Soma dos % por categoria de cor (para tabelas). */
export function pctPorCategoria(pct, config) {
  const soma = { funcionando: 0, parada: 0, alerta: 0 };
  for (const [id, v] of Object.entries(pct)) {
    const cat = config.estadoPorId[id]?.categoria;
    if (cat in soma) soma[cat] += v;
  }
  return soma;
}

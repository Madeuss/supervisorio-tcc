// Página "Linha ao vivo": sinótico (1 s), indicadores, linha do tempo e gargalo (5 s).

import {
  api, carregarConfig, desenharGargalo, desenharLinhaDoTempo, escapar, fmtDuracao, fmtHora, fmtInt,
  fmtPct, ICONE_ESTADO, icone, iniciarTema, repetir, atualizarVivo,
} from "./comum.js";

iniciarTema();

const JANELAS = { 300: "últimos 5 min", 900: "últimos 15 min", 3600: "última hora" };
let janela = Number(new URLSearchParams(location.search).get("janela")) || 900;
if (!JANELAS[janela]) janela = 900;

const aviso = document.getElementById("aviso");
let config;
let ultimoAtual;
let gargaloAtual = null;
let ultimoResumo = null;

function mostrarAviso(html) {
  aviso.innerHTML = html ? `${icone("falha")}<span>${html}</span>` : "";
  aviso.hidden = !html;
}

// ------------------------------------------------------------------ sinótico

function montarSinotico() {
  document.getElementById("sinotico").innerHTML = config.maquinas.map((m, i) => `
    <li class="maquina" id="m${m.endereco}">
      ${i > 0 ? `<span class="peca-entrada" hidden title="Peça esperando na entrada"></span>` : ""}
      <article class="bloco" data-cat="desconhecido" aria-labelledby="m${m.endereco}-nome">
        <div class="bloco-topo"><span class="bloco-id">M${m.endereco}</span>
          <h3 class="bloco-nome" id="m${m.endereco}-nome">${escapar(m.nome)}</h3></div>
        <p class="bloco-estado">${icone("semcom")}<span>Sem leitura</span></p>
        <p class="bloco-detalhe"></p>
        <dl class="bloco-numeros">
          <div><dt>Peças</dt><dd class="pecas">—</dd></div>
          <div><dt>Refugo</dt><dd class="refugo">—</dd></div>
        </dl>
      </article>
      <p class="selo-gargalo" hidden>${icone("alvo")}<span>GARGALO</span></p>
    </li>`).join("");
}

function atualizarSinotico(atual) {
  const velho = !atual.coletor_ativo;
  for (const m of atual.maquinas) {
    const li = document.getElementById(`m${m.endereco}`);
    const bloco = li.querySelector(".bloco");
    const e = m.estado ? config.estadoPorId[m.estado] : null;
    const cat = velho || !e ? "desconhecido" : e.categoria;
    bloco.dataset.cat = cat;
    li.querySelector(".bloco-estado").innerHTML = e
      ? `${icone(ICONE_ESTADO[m.estado])}<span>${escapar(e.rotulo)}</span>`
      : `${icone("semcom")}<span>Sem leitura</span>`;

    let detalhe = "";
    if (e && m.estado === "FALHA" && m.codigo_falha) {
      detalhe = `Cód. ${m.codigo_falha} · ${escapar(config.codigos_falha[m.codigo_falha] ?? "?")}`;
    } else if (e && m.desde) {
      detalhe = `há <span class="num">${fmtDuracao(atual.agora - m.desde)}</span>`;
    }
    if (velho && m.ts) detalhe = `última leitura <span class="num">${fmtHora(m.ts)}</span>`;
    li.querySelector(".bloco-detalhe").innerHTML = detalhe;
    li.querySelector(".pecas").textContent = fmtInt(m.contador);
    li.querySelector(".refugo").textContent = fmtInt(m.refugo);

    const peca = li.querySelector(".peca-entrada");
    if (peca) peca.hidden = velho || !m.entradas || m.entradas[4] !== "1";
  }
}

function marcarGargalo(g) {
  for (const li of document.querySelectorAll(".maquina")) {
    const eh = g && g.endereco != null && li.id === `m${g.endereco}`;
    li.toggleAttribute("data-gargalo", eh);
    const selo = li.querySelector(".selo-gargalo");
    selo.hidden = !eh;
    if (eh) {
      selo.dataset.confirmado = g.confirmado;
      selo.innerHTML = `${icone("alvo")}<span>GARGALO</span><span class="num">${fmtPct(g.ativo_pct)}</span>`;
      selo.title = g.confirmado ? "Gargalo confirmado pelo padrão da linha" : "Mais ativa, mas o padrão ainda não confirma";
    }
  }
}

// ------------------------------------------------------------------ indicadores

function desenharIndicadores(resumo, atual) {
  const l = resumo.linha;
  const paradas = atual?.coletor_ativo
    ? atual.maquinas.filter((m) => m.estado && config.estadoPorId[m.estado].categoria === "parada").length
    : null;
  const catParadas = paradas == null ? "desconhecido" : paradas ? "parada" : "funcionando";
  document.getElementById("indicadores").innerHTML = `
    <div class="indicador"><dt>Peças boas na saída</dt><dd>${fmtInt(l.pecas_boas)}</dd></div>
    <div class="indicador"><dt>Ritmo da linha</dt><dd>${fmtInt(l.pecas_por_hora)}<small>peças/h</small></dd></div>
    <div class="indicador"><dt>Refugo</dt><dd>${fmtPct(l.refugo_pct)}<small>${fmtInt(l.refugo)} peças</small></dd></div>
    <div class="indicador" data-cat="${catParadas}"><dt>Máquinas paradas agora</dt><dd>${paradas ?? "—"}<small>de ${config.maquinas.length}</small></dd></div>`;
}

// ------------------------------------------------------------------ ciclos de atualização

async function cicloAtual() {
  try {
    const atual = await api("/api/atual");
    ultimoAtual = atual;
    atualizarVivo(atual);
    atualizarSinotico(atual);
    requestAnimationFrame(() => document.body.classList.add("pronto"));
    if (ultimoResumo) desenharIndicadores(ultimoResumo, atual);
    document.body.toggleAttribute("data-velho", !atual.coletor_ativo);
    if (!atual.ultima_leitura) {
      mostrarAviso("Nenhuma leitura ainda. O coletor está rodando? <code>python -m coletor</code>");
    } else if (!atual.coletor_ativo) {
      mostrarAviso(`Dados desatualizados: a última leitura foi às <span class="num">${fmtHora(atual.ultima_leitura)}</span>
        (há ${fmtDuracao(atual.agora - atual.ultima_leitura)}). Verifique se o coletor está rodando.`);
    } else {
      mostrarAviso("");
    }
  } catch (erro) {
    atualizarVivo(null, erro);
    mostrarAviso(erro.status === 503
      ? "O coletor ainda não gravou nenhum dado. Inicie com <code>python -m coletor</code>."
      : "Sem conexão com o servidor do supervisório. A tela volta sozinha quando ele responder.");
  }
}

async function cicloJanela() {
  let resumo, tempo;
  try {
    [resumo, tempo] = await Promise.all([
      api("/api/resumo", { janela }),
      api("/api/linha-do-tempo", { janela, segmentos: 600 }),
    ]);
  } catch (erro) {
    const msg = erro.status === 503 ? "Aguardando as primeiras leituras do coletor." : "Sem conexão com o servidor.";
    if (!ultimoResumo) {
      document.getElementById("linha-do-tempo").innerHTML = `<p class="tempo-vazio">${msg}</p>`;
      document.getElementById("gargalo").innerHTML = `<p class="gargalo-ativo">${msg}</p>`;
    }
    return;  // se já havia dados, mantém o último quadro; a faixa de aviso explica
  }
  gargaloAtual = resumo.gargalo;
  ultimoResumo = resumo;
  marcarGargalo(gargaloAtual);
  desenharIndicadores(resumo, ultimoAtual);
  desenharLinhaDoTempo(document.getElementById("linha-do-tempo"), tempo, config);
  desenharGargalo(document.getElementById("gargalo"), resumo, config);
  document.getElementById("sub-tempo").textContent = JANELAS[janela];
  document.getElementById("sub-gargalo").textContent = JANELAS[janela];
}

function escolherJanela(nova, ciclo) {
  janela = nova;
  for (const b of document.querySelectorAll("#janelas button")) b.setAttribute("aria-pressed", Number(b.dataset.janela) === janela);
  const url = new URL(location);
  url.searchParams.set("janela", janela);
  history.replaceState(null, "", url);
  ciclo?.agora();
}

async function iniciar() {
  try {
    config = await carregarConfig();
  } catch (erro) {
    atualizarVivo(null, erro);
    mostrarAviso("Sem conexão com o servidor do supervisório. Recarregue a página quando ele estiver no ar.");
    return;
  }
  montarSinotico();
  repetir(cicloAtual, 1000);
  const ciclo = repetir(cicloJanela, 5000);
  escolherJanela(janela);
  document.getElementById("janelas").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-janela]");
    if (b) escolherJanela(Number(b.dataset.janela), ciclo);
  });
}

iniciar();

// Página "Histórico": indicadores, tempo em cada estado, linha do tempo, gargalo e ocorrências
// de um período escolhido. Período no endereço (?inicio=&fim=, segundos Unix) para poder compartilhar.

import {
  api, carregarConfig, desenharGargalo, desenharLinhaDoTempo, escapar, fmtDataHora, fmtDuracao,
  fmtInt, fmtPct, ORDEM_ESTADOS, pctPorCategoria, iniciarTema, repetir, atualizarVivo,
} from "./comum.js";

iniciarTema();

let config;
const campoInicio = document.getElementById("inicio");
const campoFim = document.getElementById("fim");
const erroFiltro = document.getElementById("erro-filtro");
const resultado = document.getElementById("resultado");

// datetime-local trabalha em hora local, sem fuso: converte à mão
const paraCampo = (ts) => {
  const d = new Date(ts * 1000);
  const p = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`;
};
const doCampo = (valor) => (valor ? new Date(valor).getTime() / 1000 : NaN);

function atalho(nome) {
  const agora = Date.now() / 1000;
  if (nome === "hoje") {
    const d = new Date(); d.setHours(0, 0, 0, 0);
    return [d.getTime() / 1000, agora];
  }
  return [agora - { "1h": 3600, "8h": 8 * 3600, "24h": 24 * 3600 }[nome], agora];
}

function marcarAtalho(nome) {
  for (const b of document.querySelectorAll("#atalhos button")) b.setAttribute("aria-pressed", b.dataset.atalho === nome);
}

// ------------------------------------------------------------------ seções

function secaoIndicadores(r) {
  const l = r.linha;
  const cobertura = r.cobertura ? fmtDuracao(r.cobertura[1] - r.cobertura[0]) : "—";
  return `<dl class="indicadores" aria-label="Indicadores do período">
    <div class="indicador"><dt>Peças boas na saída</dt><dd>${fmtInt(l.pecas_boas)}</dd></div>
    <div class="indicador"><dt>Ritmo da linha</dt><dd>${fmtInt(l.pecas_por_hora)}<small>peças/h</small></dd></div>
    <div class="indicador"><dt>Refugo</dt><dd>${fmtPct(l.refugo_pct)}<small>${fmtInt(l.refugo)} peças</small></dd></div>
    <div class="indicador"><dt>Tempo com dados</dt><dd>${cobertura}</dd></div>
  </dl>`;
}

function secaoEstados(r) {
  const linhas = r.maquinas.map((m) => {
    const pilha = ORDEM_ESTADOS.filter((id) => id !== "SEM_COMUNICACAO" && m.pct[id] > 0).map((id) => {
      const e = config.estadoPorId[id];
      return `<span data-cat="${e.categoria}" data-estado="${id}" class="seg-pilha" style="width:${m.pct[id]}%"
        title="${escapar(e.rotulo)}: ${fmtPct(m.pct[id])}"></span>`;
    }).join("");
    const cat = pctPorCategoria(m.pct, config);
    const ehGargalo = r.gargalo.endereco === m.endereco;
    return `<tr>
      <td><span class="num">M${m.endereco}</span> ${escapar(m.nome)}${ehGargalo ? ' <strong class="marca-gargalo">gargalo</strong>' : ""}</td>
      <td><div class="barra-pilha" role="img" aria-label="Distribuição dos estados de ${escapar(m.nome)}">${pilha}</div></td>
      <td class="direita"><b>${fmtPct(m.ativo_pct)}</b></td>
      <td class="direita" data-cat="funcionando"><span class="txt-st">${fmtPct(cat.funcionando)}</span></td>
      <td class="direita" data-cat="parada"><span class="txt-st">${fmtPct(cat.parada)}</span></td>
      <td class="direita" data-cat="alerta"><span class="txt-st">${fmtPct(cat.alerta)}</span></td>
      <td class="direita">${fmtDuracao(m.sem_comunicacao_s)}</td>
      <td class="direita">${fmtInt(m.pecas)}</td>
      <td class="direita">${fmtInt(m.refugo)}</td>
    </tr>`;
  }).join("");
  return `<section class="painel" aria-labelledby="t-estados">
    <div class="painel-titulo"><h2 id="t-estados">Tempo em cada estado</h2>
      <span class="sub">% do tempo com comunicação; ativo = produzindo + falha</span></div>
    <div class="rolagem"><table class="tabela">
      <thead><tr><th scope="col">Máquina</th><th scope="col">Distribuição</th><th scope="col" class="direita">Ativo</th>
        <th scope="col" class="direita">Funcionando</th><th scope="col" class="direita">Parada</th>
        <th scope="col" class="direita">Alerta</th><th scope="col" class="direita">Sem com.</th>
        <th scope="col" class="direita">Peças</th><th scope="col" class="direita">Refugo</th></tr></thead>
      <tbody>${linhas}</tbody></table></div>
  </section>`;
}

function secaoOcorrencias(ocorrencias) {
  const porMaquina = new Map(config.maquinas.map((m) => [m.endereco, { falhas: [], est: {} }]));
  for (const o of ocorrencias) {
    const alvo = porMaquina.get(o.maquina);
    if (!alvo) continue;
    if (o.estado === "FALHA") alvo.falhas.push(o);
    const acc = (alvo.est[o.estado] ??= { vezes: 0, segundos: 0 });
    acc.vezes += o.vezes; acc.segundos += o.segundos;
  }
  const celula = (x) => (x && x.segundos > 0
    ? `${fmtInt(x.vezes)}× · ${fmtDuracao(x.segundos)}` : `<span class="nada">—</span>`);
  const linhas = config.maquinas.map((m) => {
    const d = porMaquina.get(m.endereco);
    const pior = d.falhas.filter((f) => f.codigo_falha).sort((a, b) => b.segundos - a.segundos)[0];
    const causa = pior ? `${pior.codigo_falha} · ${escapar(config.codigos_falha[pior.codigo_falha] ?? "?")}` : '<span class="nada">—</span>';
    return `<tr><td><span class="num">M${m.endereco}</span> ${escapar(m.nome)}</td>
      <td class="direita">${celula(d.est.FALHA)}</td><td>${causa}</td>
      <td class="direita">${celula(d.est.EMERGENCIA)}</td><td class="direita">${celula(d.est.DESLIGADA)}</td>
      <td class="direita">${celula(d.est.PARADA_NAO_JUSTIFICADA)}</td><td class="direita">${celula(d.est.SEM_COMUNICACAO)}</td></tr>`;
  }).join("");
  return `<section class="painel" aria-labelledby="t-ocorr">
    <div class="painel-titulo"><h2 id="t-ocorr">Paradas e ocorrências</h2><span class="sub">vezes que começou no período · tempo total</span></div>
    <div class="rolagem"><table class="tabela">
      <thead><tr><th scope="col">Máquina</th><th scope="col" class="direita">Falhas</th><th scope="col">Falha que mais parou</th>
        <th scope="col" class="direita">Emergência</th><th scope="col" class="direita">Desligada</th>
        <th scope="col" class="direita">Parada não justificada</th><th scope="col" class="direita">Sem comunicação</th></tr></thead>
      <tbody>${linhas}</tbody></table></div>
  </section>`;
}

// ------------------------------------------------------------------ carregar

async function carregar(inicio, fim) {
  erroFiltro.textContent = "";
  if (!(inicio < fim)) { erroFiltro.textContent = "O início precisa ser antes do fim."; return; }
  if (fim - inicio > 31 * 86400) { erroFiltro.textContent = "Escolha no máximo 31 dias."; return; }
  campoInicio.value = paraCampo(inicio);
  campoFim.value = paraCampo(fim);
  const url = new URL(location);
  url.searchParams.set("inicio", Math.round(inicio));
  url.searchParams.set("fim", Math.round(fim));
  history.replaceState(null, "", url);
  document.getElementById("sub-periodo").textContent = `${fmtDataHora(inicio)} até ${fmtDataHora(fim)}`;

  resultado.setAttribute("aria-busy", "true");
  try {
    const p = { inicio, fim };
    const [resumo, tempo, ocorr] = await Promise.all([
      api("/api/resumo", p), api("/api/linha-do-tempo", { ...p, segmentos: 600 }), api("/api/ocorrencias", p),
    ]);
    if (!resumo.cobertura) {
      resultado.innerHTML = `<div class="painel vazio"><h2>Sem dados neste período</h2>
        <p>O coletor não gravou nada entre ${fmtDataHora(inicio)} e ${fmtDataHora(fim)}. Escolha outro período.</p></div>`;
      return;
    }
    resultado.innerHTML = `<div class="pilha">${secaoIndicadores(resumo)}
      <div class="grade-2">
        <section class="painel" aria-labelledby="t-tempo"><div class="painel-titulo"><h2 id="t-tempo">Estados ao longo do tempo</h2></div><div id="tempo"></div></section>
        <section class="painel" aria-labelledby="t-garg"><div class="painel-titulo"><h2 id="t-garg">Gargalo do período</h2></div><div id="garg"></div></section>
      </div>
      ${secaoEstados(resumo)}${secaoOcorrencias(ocorr.ocorrencias)}</div>`;
    desenharLinhaDoTempo(document.getElementById("tempo"), tempo, config);
    desenharGargalo(document.getElementById("garg"), resumo, config);
  } catch (erro) {
    resultado.innerHTML = erro.status === 503
      ? `<div class="painel vazio"><h2>Ainda não há histórico</h2><p>O coletor não gravou nenhum dado. Inicie com <code>python -m coletor</code>.</p></div>`
      : `<div class="painel vazio"><h2>Não foi possível carregar</h2><p>${escapar(erro.message)}</p></div>`;
  } finally {
    resultado.removeAttribute("aria-busy");
  }
}

async function iniciar() {
  repetir(async () => {
    try { atualizarVivo(await api("/api/atual")); } catch (e) { atualizarVivo(null, e); }
  }, 2000);
  try {
    config = await carregarConfig();
  } catch (erro) {
    resultado.innerHTML = `<div class="painel vazio"><h2>Servidor fora do ar</h2><p>Recarregue a página quando o supervisório estiver no ar.</p></div>`;
    return;
  }
  document.getElementById("atalhos").addEventListener("click", (ev) => {
    const b = ev.target.closest("button[data-atalho]");
    if (!b) return;
    marcarAtalho(b.dataset.atalho);
    carregar(...atalho(b.dataset.atalho));
  });
  document.getElementById("filtro").addEventListener("submit", (ev) => {
    ev.preventDefault();
    marcarAtalho(null);
    carregar(doCampo(campoInicio.value), doCampo(campoFim.value));
  });
  const q = new URLSearchParams(location.search);
  if (q.has("inicio") && q.has("fim")) {
    carregar(Number(q.get("inicio")), Number(q.get("fim")));
  } else {
    marcarAtalho("1h");
    carregar(...atalho("1h"));
  }
}

iniciar();

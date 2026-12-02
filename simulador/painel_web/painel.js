// Painel das Máquinas: monta um gabinete por máquina e atualiza a cada 0,5 s.
// Os comandos vão para a API do simulador (mesmo processo que fala Modbus).

const LAMPADAS = [  // os 6 bits do mapa de registradores (entradas discretas)
  { rotulo: "Ligada", cat: "funcionando" },
  { rotulo: "Emergência", cat: "parada" },
  { rotulo: "Falha", cat: "parada" },
  { rotulo: "Em ciclo", cat: "funcionando" },
  { rotulo: "Peça na entrada", cat: "alerta" },
  { rotulo: "Saída ocupada", cat: "alerta" },
];

let estado = null;
const gabinetes = new Map();

// ------------------------------------------------------------------ utilidades

const $ = (sel, raiz = document) => raiz.querySelector(sel);
const fmtInt = new Intl.NumberFormat("pt-BR").format;
const relogio = (s) => {
  s = Math.floor(s);
  return `${String(Math.floor(s / 3600)).padStart(2, "0")}:${String(Math.floor(s / 60) % 60).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
};
const escapar = (t) => String(t).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);

function icone(nome) {
  const c = {
    sol: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2m-7.1-17.1 1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M6.3 17.7l-1.4 1.4M19.1 4.9l-1.4 1.4"/>',
    lua: '<path d="M21 12.8A9 9 0 1 1 11.2 3 7 7 0 0 0 21 12.8z"/>',
    externo: '<path d="M15 3h6v6"/><path d="M10 14 21 3"/><path d="M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/>',
    cadeado: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 8 0v4"/>',
    aberto: '<rect x="4" y="11" width="16" height="10" rx="2"/><path d="M8 11V7a4 4 0 0 1 7.5-2"/>',
  }[nome];
  return `<svg class="icone" viewBox="0 0 24 24" aria-hidden="true">${c}</svg>`;
}

let timerErro;
function mostrarErro(msg) {
  const el = $("#erro");
  el.textContent = msg;
  el.hidden = false;
  clearTimeout(timerErro);
  timerErro = setTimeout(() => { el.hidden = true; }, 4000);
}

// ------------------------------------------------------------------ API

async function buscar() {
  const r = await fetch("/api/estado", { cache: "no-store" });
  if (!r.ok) throw new Error(r.statusText);
  return r.json();
}

async function enviar(caminho, corpo) {
  try {
    const r = await fetch(caminho, {
      method: "POST", headers: cabecalhos(),
      body: corpo === undefined ? undefined : JSON.stringify(corpo),
    });
    const dados = await r.json();
    if (r.status === 401 || r.status === 429) {  // sem PIN, PIN trocado ou bloqueado por tentativas
      if (r.status === 401) esquecerPin();
      abrirPin(r.status === 429 ? dados.detail : "Digite o PIN para usar os botões.");
      return;
    }
    if (!r.ok) {
      mostrarErro(typeof dados.detail === "string" ? dados.detail : "Valor inválido.");
      return;
    }
    desenhar(dados);
  } catch {
    mostrarErro("O simulador não respondeu. Ele ainda está rodando?");
  }
}
const cmd = (n, acao, valor) => enviar(`/api/maquinas/${n}/${acao}`, valor === undefined ? undefined : { valor });

// ------------------------------------------------------------------ PIN (só com o simulador iniciado com --pin)

let pin = null;
try { pin = localStorage.getItem("painel.pin"); } catch { /* sem armazenamento: pede a cada visita */ }
let pinPerguntado = false;

function cabecalhos() {
  const h = { "Content-Type": "application/json" };
  if (pin) h["X-PIN"] = pin;
  return h;
}

function guardarPin(valor) {
  pin = valor;
  try { localStorage.setItem("painel.pin", valor); } catch { /* vale só nesta visita */ }
}

function esquecerPin() {
  pin = null;
  try { localStorage.removeItem("painel.pin"); } catch { /* nada a limpar */ }
}

function abrirPin(mensagem = "") {
  const dialogo = $("#dialogo-pin");
  $("#erro-pin").textContent = mensagem;
  $("#campo-pin").value = "";
  $("#campo-pin").removeAttribute("aria-invalid");
  if (!dialogo.open) dialogo.showModal();
  $("#campo-pin").focus();
}

function desenharPin(e) {
  const botao = $("#botao-pin");
  botao.hidden = !e.pin_exigido;
  if (!e.pin_exigido) return;
  const liberado = Boolean(pin);
  botao.dataset.liberado = String(liberado);
  botao.innerHTML = liberado ? `${icone("aberto")}Botões liberados` : `${icone("cadeado")}Liberar botões`;
  botao.title = liberado ? "Clique para bloquear de novo neste aparelho" : "";
  if (pinPerguntado) return;
  pinPerguntado = true;
  if (!liberado) { abrirPin(); return; }
  // PIN guardado de outra vez: o simulador pode ter sido reiniciado com outro PIN.
  fetch("/api/pin", { method: "POST", headers: cabecalhos() }).then((r) => {
    if (r.status === 401) { esquecerPin(); desenharPin(e); abrirPin("O PIN mudou desde a última vez."); }
  }).catch(() => {});
}

function iniciarPin() {
  $("#botao-pin").addEventListener("click", () => {
    if (pin) { esquecerPin(); if (estado) desenharPin(estado); } else abrirPin();
  });
  $("#pin-olhar").addEventListener("click", () => $("#dialogo-pin").close());
  $("#form-pin").addEventListener("submit", async (ev) => {
    ev.preventDefault();
    const campo = $("#campo-pin");
    const valor = campo.value.trim();
    const erro = (msg) => { $("#erro-pin").textContent = msg; campo.setAttribute("aria-invalid", "true"); campo.select(); };
    if (!/^\d{4,8}$/.test(valor)) return erro("O PIN tem de 4 a 8 números.");
    try {
      const r = await fetch("/api/pin", { method: "POST", headers: { "Content-Type": "application/json", "X-PIN": valor } });
      if (r.ok) {
        guardarPin(valor);
        $("#dialogo-pin").close();
        if (estado) desenharPin(estado);
        return;
      }
      const dados = await r.json();
      erro(r.status === 429 ? dados.detail : "PIN incorreto.");
    } catch {
      erro("O simulador não respondeu.");
    }
  });
}

// ------------------------------------------------------------------ situação local da máquina

function situacao(m) {
  if (m.emergencia) return ["Emergência", "parada"];
  if (m.falha) return ["Falha", "parada"];
  if (!m.ligada) return ["Desligada", "parada"];
  if (m.em_ciclo) return ["Em ciclo", "funcionando"];
  if (m.bloqueada) return ["Bloqueada", "alerta"];
  if (!m.entradas[4]) return ["Aguardando peça", "alerta"];
  return ["Parada", "parada"];
}

function barramento(m) {
  if (!m.cabo_conectado) return [false, "Cabo desconectado: não responde ao supervisório"];
  if (m.conflito_com.length) return [false, "Conflito de endereço: não responde ao supervisório"];
  if (m.endereco_modbus !== m.endereco_supervisorio) return [false, `Responde no endereço ${m.endereco_modbus}, mas o supervisório procura no ${m.endereco_supervisorio}`];
  return [true, `Respondendo no endereço Modbus ${m.endereco_modbus}`];
}

// ------------------------------------------------------------------ montar (uma vez)

function montarGabinete(m, codigos, faixa) {
  const li = document.createElement("li");
  li.className = "gabinete";
  const opcoes = Object.entries(codigos).map(([c, t]) => `<option value="${c}">${c} · ${escapar(t)}</option>`).join("");
  li.innerHTML = `
    <div class="placa"><span class="placa-num">M${m.numero}</span><h2>${escapar(m.nome)}</h2></div>
    <p class="situacao" aria-live="polite"></p>
    <p class="barramento"></p>
    <div class="lampadas" role="group" aria-label="Sinais enviados ao supervisório">
      ${LAMPADAS.map((l, i) => `<div class="lampada" data-cat="${l.cat}"><i aria-hidden="true"></i>${l.rotulo}<small>DI${i}</small><span class="so-leitor estado-lampada"></span></div>`).join("")}
    </div>

    <div class="controle"><span>Chave geral</span>
      <div class="chave" role="group" aria-label="Chave geral da M${m.numero}">
        <button type="button" data-ligar="false" data-cat="parada">0 · Desligada</button>
        <button type="button" data-ligar="true" data-cat="funcionando">I · Ligada</button>
      </div></div>

    <div class="controle"><span>Falha</span>
      <div class="linha-ctrl provocar">
        <select aria-label="Código da falha da M${m.numero}">${opcoes}</select>
        <button class="botao" type="button" data-acao="falha">Provocar</button>
      </div>
      <div class="falha-ativa" hidden><span class="texto-falha"></span>
        <button class="botao" type="button" data-acao="reparar">Reparar</button></div>
    </div>

    <div class="controle"><span>Cabo RS485</span>
      <div class="chave" role="group" aria-label="Cabo RS485 da M${m.numero}">
        <button type="button" data-cabo="false" data-cat="alerta">Desconectado</button>
        <button type="button" data-cabo="true" data-cat="funcionando">Conectado</button>
      </div></div>

    <div class="controle"><span>Endereço Modbus</span>
      <form class="linha-ctrl endereco">
        <input type="number" min="${faixa[0]}" max="${faixa[1]}" required aria-label="Endereço Modbus da M${m.numero}">
        <button class="botao" type="submit">Aplicar</button>
        <button class="botao" type="button" data-acao="padrao" title="Voltar ao endereço ${m.endereco_supervisorio}">Padrão</button>
      </form>
      <p class="aviso-end" hidden></p>
    </div>

    <div class="emergencia">
      <div class="placa-emg"><button class="cogumelo" type="button" aria-label="Botão de emergência da M${m.numero}">EMERG.</button></div>
      <p class="estado-emg"></p>
      <button class="botao botao-rearmar" type="button" hidden>Rearmar emergência</button>
    </div>

    <div class="contadores">
      <div>Peças<b class="c-pecas"></b></div>
      <div>Refugo<b class="c-refugo"></b></div>
      <div>Fila na entrada<b class="c-fila"></b></div>
    </div>`;

  const n = m.numero;
  li.addEventListener("click", (ev) => {
    const b = ev.target.closest("button");
    if (!b) return;
    if (b.dataset.ligar) cmd(n, "ligada", b.dataset.ligar === "true");
    else if (b.dataset.cabo) cmd(n, "cabo", b.dataset.cabo === "true");
    else if (b.dataset.acao === "falha") cmd(n, "falha", Number($("select", li).value));
    else if (b.dataset.acao === "reparar") cmd(n, "reparar");
    else if (b.dataset.acao === "padrao") { $("input", li).dataset.sujo = ""; cmd(n, "endereco", m.endereco_supervisorio); }
    else if (b.classList.contains("cogumelo")) cmd(n, "emergencia", true);  // trava: só rearma pelo botão
    else if (b.classList.contains("botao-rearmar")) cmd(n, "emergencia", false);
  });
  const entrada = $("input", li);
  entrada.addEventListener("input", () => { entrada.dataset.sujo = "1"; });
  $("form", li).addEventListener("submit", (ev) => {
    ev.preventDefault();
    entrada.dataset.sujo = "";
    cmd(n, "endereco", Number(entrada.value));
  });
  return li;
}

// ------------------------------------------------------------------ atualizar

function atualizarGabinete(li, m, codigos, capacidade) {
  const [texto, cat] = situacao(m);
  const sit = $(".situacao", li);
  sit.dataset.cat = cat;
  sit.textContent = texto;
  const [ok, msgBarr] = barramento(m);
  const barr = $(".barramento", li);
  barr.dataset.ok = ok;
  barr.textContent = msgBarr;

  li.querySelectorAll(".lampada").forEach((el, i) => {
    el.dataset.acesa = m.entradas[i];
    $(".estado-lampada", el).textContent = m.entradas[i] ? ": acesa" : ": apagada";
  });
  li.querySelectorAll("[data-ligar]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.ligar === String(m.ligada))));
  li.querySelectorAll("[data-cabo]").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.cabo === String(m.cabo_conectado))));

  $(".provocar", li).hidden = m.falha;
  const fa = $(".falha-ativa", li);
  fa.hidden = !m.falha;
  if (m.falha) $(".texto-falha", fa).textContent = `Falha ${m.codigo_falha} · ${codigos[m.codigo_falha] ?? "?"}`;

  const entrada = $("input", li);
  if (document.activeElement !== entrada && !entrada.dataset.sujo) entrada.value = m.endereco_modbus;
  const aviso = $(".aviso-end", li);
  if (m.conflito_com.length) {
    aviso.hidden = false; aviso.dataset.tipo = "conflito";
    aviso.textContent = `Conflito: ${m.conflito_com.map((x) => `M${x}`).join(", ")} também está no endereço ${m.endereco_modbus}. Num RS485 as respostas colidem e nenhuma chega.`;
  } else if (m.endereco_modbus !== m.endereco_supervisorio) {
    aviso.hidden = false; aviso.dataset.tipo = "diferente";
    aviso.textContent = `O supervisório procura esta máquina no endereço ${m.endereco_supervisorio}: lá ela vai aparecer sem comunicação.`;
  } else {
    aviso.hidden = true;
  }

  const cog = $(".cogumelo", li);
  cog.setAttribute("aria-pressed", String(m.emergencia));
  const est = $(".estado-emg", li);
  est.dataset.acionada = m.emergencia;
  est.textContent = m.emergencia ? "ACIONADA · travada" : "Pronta";
  $(".botao-rearmar", li).hidden = !m.emergencia;

  $(".c-pecas", li).textContent = fmtInt(m.contador);
  $(".c-refugo", li).textContent = fmtInt(m.refugo);
  $(".c-fila", li).textContent = m.fila_entrada == null ? "—" : `${m.fila_entrada} / ${capacidade}`;
  $(".c-fila", li).title = m.fila_entrada == null ? "1ª máquina: matéria-prima sempre disponível" : "";
}

function desenhar(e) {
  estado = e;
  const lista = $("#gabinetes");
  for (const m of e.maquinas) {
    if (!gabinetes.has(m.numero)) {
      const li = montarGabinete(m, e.codigos_falha, e.endereco_faixa);
      gabinetes.set(m.numero, li);
      lista.append(li);
    }
    atualizarGabinete(gabinetes.get(m.numero), m, e.codigos_falha, e.capacidade_fila);
  }

  $("#relogio").textContent = relogio(e.tempo);
  $("#velocidade").textContent = e.info?.velocidade && e.info.velocidade !== 1 ? `· ${String(e.info.velocidade).replace(".", ",")}×` : "";
  const fluxoM1 = $("#fluxo-m1");
  fluxoM1.hidden = !e.m1_externa;
  if (e.m1_externa) {
    const pendentes = e.pecas_pendentes_m1;
    fluxoM1.textContent = pendentes
      ? `M1 externa · Peças aguardando espaço na M2: ${fmtInt(pendentes)}.`
      : "A M1 externa alimenta a fila da M2.";
  }
  const grupo = $("#cenarios");
  if (!grupo.children.length) {
    grupo.innerHTML = e.cenarios.map((c) => `<button type="button" data-cenario="${c}">${c[0].toUpperCase()}${c.slice(1)}</button>`).join("");
    grupo.addEventListener("click", (ev) => {
      const b = ev.target.closest("button[data-cenario]");
      if (b) enviar("/api/cenario", { valor: b.dataset.cenario });
    });
  }
  grupo.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b.dataset.cenario === e.cenario)));
  desenharPin(e);
  if (e.info?.porta_supervisorio) $("#link-sup").href = `${location.protocol}//${location.hostname}:${e.info.porta_supervisorio}/`;

  const ev = $("#eventos");
  ev.innerHTML = e.eventos.length
    ? e.eventos.map((x) => `<li><time>${relogio(x.tempo)}</time><span>${escapar(x.texto)}</span></li>`).join("")
    : '<li class="vazio">Nenhum evento ainda.</li>';
}

// ------------------------------------------------------------------ tema e ciclo

function iniciarTema() {
  const botao = $(".botao-tema");
  const aplicar = (t) => {
    document.documentElement.dataset.tema = t;
    const outro = t === "escuro" ? "claro" : "escuro";
    botao.setAttribute("aria-label", `Mudar para tema ${outro}`);
    botao.innerHTML = icone(t === "escuro" ? "sol" : "lua");
  };
  aplicar(document.documentElement.dataset.tema || "escuro");
  botao.addEventListener("click", () => {
    const novo = document.documentElement.dataset.tema === "claro" ? "escuro" : "claro";
    try { localStorage.setItem("painel.tema", novo); } catch { /* só nesta visita */ }
    aplicar(novo);
  });
}

async function ciclo() {
  if (!document.hidden) {
    try { desenhar(await buscar()); } catch { mostrarErro("O simulador não respondeu. Ele ainda está rodando?"); }
  }
  setTimeout(ciclo, 500);
}

$("#link-sup").insertAdjacentHTML("beforeend", icone("externo"));
iniciarTema();
iniciarPin();
ciclo();

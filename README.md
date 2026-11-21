# Supervisório de linha com detecção de gargalo

TCC de Engenharia Elétrica. Supervisório que lê 5 máquinas em sequência via Modbus RTU,
mostra o estado de cada uma, guarda o histórico e aponta o gargalo da linha.

## Atalhos (`tcc.cmd`)

Como os "scripts" de um `package.json`. No terminal do VS Code (PowerShell), na pasta do projeto:

| Comando | O que faz |
|---|---|
| `.\tcc instalar` | cria o `.venv` e instala as dependências (uma vez por computador, ou quando o `requirements.txt` mudar) |
| `.\tcc demo` | sobe tudo, 5× mais rápido; painel só neste computador |
| `.\tcc feira 4821` | igual ao `demo`, com o painel liberado no tablet com esse PIN |
| `.\tcc real` | sobe tudo em tempo real (ensaios com peças/h) |
| `.\tcc testes` | roda os testes automáticos |

Opções extras vão direto para o `iniciar.py`: `.\tcc demo --cenario melhoria`. Sem argumento,
`.\tcc` lista os comandos. Em outros terminais:

| Terminal | Como chamar |
|---|---|
| PowerShell (padrão do VS Code) | `.\tcc demo` |
| Prompt de Comando (cmd) | `tcc demo` |
| Git Bash | `./tcc.cmd demo` (o `\` no Bash é escape). Para digitar só `tcc demo`: `echo "alias tcc='./tcc.cmd'" >> ~/.bashrc` |

## Preparar o ambiente (sem o atalho)

```powershell
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

## Rodar a demo inteira (um comando)

```powershell
python iniciar.py                                  # cenário base, tempo real
python iniciar.py --cenario melhoria --velocidade 5
```

Com o `.venv` ativado (senão, `.venv\Scripts\python iniciar.py`). Sobe simulador, coletor e
supervisório. Duas telas:

| Endereço | Tela | Papel |
|---|---|---|
| **http://localhost:8000** | Supervisório | o "SCADA": só lê as máquinas pelo Modbus |
| **http://localhost:8001** | Painel das Máquinas | os botões de cada máquina (o "chão de fábrica") |

Outras telas da rede abrem `http://<ip-deste-computador>:8000` (o IP aparece no terminal); o
painel só abre em outro aparelho com `--pin` (veja abaixo). O terminal fica com o console do simulador (comandos abaixo); `q` encerra tudo.

## Painel das Máquinas

Representa o painel físico ao lado de cada máquina. Cada uma tem:

- **lâmpadas** com os 6 sinais que o CLP manda ao supervisório (DI0 a DI5);
- **chave geral** liga/desliga;
- **falha**: escolhe o código (sobrecarga, sensor, atolamento, falta de ar) e provoca; "Reparar" limpa;
- **cabo RS485**: desconectar faz a máquina parar de responder (o supervisório mostra "sem comunicação");
- **endereço Modbus** (1 a 247): mude e a máquina passa a responder no endereço novo. O
  supervisório continua procurando no endereço de fábrica (M3 no 3), então ela aparece sem
  comunicação lá. Duas máquinas no mesmo endereço = **conflito**: num RS485 as respostas
  colidem e nenhuma das duas chega. "Padrão" volta ao endereço de fábrica;
- **botão de emergência**: trava ao ser apertado e só solta com "Rearmar", como o físico.

No topo, o **cenário** pode ser trocado com a linha rodando (Base → Melhoria): em alguns minutos
o gargalo migra do Processamento para a Inspeção no supervisório.

Os comandos agem no simulador, nunca pelo supervisório: o requisito "nada liga máquina pela
tela do SCADA" continua valendo. Com hardware real, estes botões seriam os físicos da máquina.

**Quem pode apertar os botões:**

| Como iniciar | Onde o painel abre | Comandos |
|---|---|---|
| `python iniciar.py` | só neste computador (`localhost:8001`) | livres |
| `python iniciar.py --pin 4821` | qualquer aparelho da rede (tablet do grupo) | pedem o PIN (4 a 8 dígitos) |

Com PIN, quem abre o painel sem saber o PIN vê tudo, mas os botões não funcionam. O tablet digita
o PIN uma vez e ele fica lembrado; "Botões liberados", no topo, bloqueia de novo. Depois de 5 PINs
errados seguidos, o aparelho fica 30 s sem poder tentar. O supervisório (`:8000`) abre sempre na
rede e não tem nenhum comando.

## Dashboard

| Endereço | Tela |
|---|---|
| `/` | **Linha ao vivo**: sinótico M1→M5, indicadores, linha do tempo e gargalo com evidências |
| `/historico` | **Histórico** de um período: tempo em cada estado, gargalo, paradas e ocorrências |
| `/api/docs` | documentação da API (só leitura) |

Parâmetros úteis no endereço, para fixar cada TV: `?tema=claro` ou `?tema=escuro`, e
`?janela=300` / `900` / `3600` (5 min, 15 min, 1 h) na tela ao vivo. Sem `?tema`, vale o botão
do cabeçalho (lembrado por navegador).

Cores: verde = funcionando, vermelho = parada (falha, emergência, desligada, parada não
justificada), amarelo = alerta de fluxo (bloqueada, aguardando peça) e dado desatualizado,
cinza = sem comunicação, azul da marca = gargalo. Detalhes e regras em `web/DESIGN.md`.

O dashboard funciona sem internet (fontes incluídas em `web/fontes/`).

## Rodar cada parte separada

Em terminais diferentes, a partir da raiz do projeto:

```powershell
python -m simulador                # 5 escravos RTU, endereços 1–5
python -m coletor                  # mestre: lê tudo a cada 1 s e grava em dados/supervisorio.db
python -m api                      # dashboard em http://localhost:8000
```

O coletor imprime cada mudança de estado na hora e, a cada minuto, o % de tempo em cada estado
nos últimos 15 min, com o gargalo e as evidências do padrão (`--resumo`, `--janela`). Se a porta
cair (simulador reiniciado, adaptador USB solto), ele marca as máquinas como "sem comunicação" e
reabre sozinho. Uma resposta perdida é tolerada: só 3 seguidas viram "sem comunicação"
(`--falhas-sem-com`).

Opções úteis do simulador: `--cenario melhoria` (o gargalo migra do Processamento para a
Inspeção), `--velocidade 10` (tempo 10x mais rápido), `--sem-eventos` (sem emergência, pausa
ou queda de comunicação aleatórias), `--seed 42` (repetível). Veja `python -m simulador -h`.

Os comandos do painel também existem no console do simulador:

| Comando | Efeito |
|---|---|
| `f 3` | falha na máquina 3 (de novo: repara) |
| `e 3` | emergência aciona/rearma |
| `d 3` | desliga/religa |
| `c 3` | desconecta/reconecta o cabo (o coletor leva timeout) |
| `a 3 9` | muda o endereço Modbus da máquina 3 para 9 |
| `m melhoria` | troca o cenário com a linha rodando |
| `s` | mostra o estado interno |
| `q` | sai |

## Porta de comunicação

O tráfego é Modbus RTU de verdade (mesmo quadro, mesmo CRC) nos três casos; só muda `--porta`:

| Situação | Simulador | Coletor |
|---|---|---|
| Desenvolvimento (padrão) | `socket://127.0.0.1:5020` | `socket://127.0.0.1:5020` |
| Par serial virtual (com0com) | `--porta COM10` | `--porta COM11` |
| Hardware RS485 | (a máquina real) | `--porta COM5` (adaptador USB-RS485) |

O padrão `socket://` leva os quadros RTU sobre TCP local e não precisa de driver. Para testar
numa porta serial de verdade no Windows, instale o [com0com](https://com0com.sourceforge.net/),
que cria um par de portas ligadas entre si (o equivalente ao `socat` do Linux).

## Validar o modelo sem Modbus

```powershell
python -m simulador.modelo --horas 8 --cenario base
python -m unittest -v
```

O primeiro comando imprime o % do tempo em cada estado por máquina. O padrão esperado do
gargalo: ele tem o maior % ativo, as máquinas antes dele ficam bloqueadas e as depois ficam
aguardando peça.

## Estrutura

| Arquivo | O que tem |
|---|---|
| `mapa.py` | mapa de registradores, nomes das máquinas e parâmetros seriais (compartilhado) |
| `simulador/modelo.py` | lógica da linha: ciclos, filas, falhas, emergência, refugo |
| `simulador/escravos.py` | camada Modbus: escravo por endereço, conflito e cabo desconectado |
| `simulador/controle.py` | comandos das máquinas (usados pelo console e pelo painel) |
| `simulador/painel.py`, `painel_web/` | Painel das Máquinas (API + página) |
| `simulador/__main__.py` | sobe Modbus, painel e console |
| `coletor/modbus.py` | mestre RTU somente leitura (só FC02/FC04), com reconexão |
| `coletor/estados.py` | derivação do estado a partir das entradas discretas |
| `coletor/coleta.py` | uma varredura: lê, deriva o estado, tolera falha isolada, conta peças |
| `coletor/banco.py` | SQLite: esquema, gravação e consultas por período |
| `coletor/gargalo.py` | indicadores por máquina e detecção do gargalo |
| `coletor/__main__.py` | laço do coletor e resumo no terminal |
| `api/app.py` | API HTTP somente leitura (FastAPI) e servidor das páginas |
| `web/` | dashboard: HTML, CSS e JavaScript puro (sem build), fontes locais, `DESIGN.md` |
| `iniciar.py` | sobe simulador + coletor + dashboard |
| `tcc.cmd` | atalhos: instalar, demo, feira, real, testes |
| `tests/` | testes do modelo, da camada Modbus, dos estados, do banco, do gargalo e da API |

## Banco de dados

`dados/supervisorio.db` (SQLite, modo WAL para a API ler enquanto o coletor grava):

| Tabela | Conteúdo |
|---|---|
| `maquinas` | endereço e nome |
| `intervalos` | estado de cada máquina ao longo do tempo: `(maquina, estado, codigo_falha, inicio, fim)` |
| `producao` | peças e refugo novos por varredura (já descontando reset/estouro do contador) |
| `leitura_atual` | última leitura de cada máquina, para a tela em tempo real |

Guardar intervalos em vez de cada leitura mantém o banco pequeno. O % de tempo num estado é a
soma das durações recortadas ao período (`Banco.tempos_por_estado`). Se o coletor ficar parado,
o buraco não é contado como estado nenhum. Tempos em segundos Unix (UTC).

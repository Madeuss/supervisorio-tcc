@echo off
rem Atalhos do projeto, como os "scripts" do package.json. No terminal, na pasta do projeto:
rem   .\tcc demo (PowerShell)    tcc demo (Prompt de Comando)    ./tcc.cmd demo (Git Bash)
setlocal
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"

set "CMD=%~1"
if "%CMD%"=="" goto ajuda
shift
set "RESTO="
:junta
if "%~1"=="" goto despacha
set RESTO=%RESTO% %1
shift
goto junta

:despacha
if /i "%CMD%"=="instalar" goto instalar
if /i "%CMD%"=="ajuda" goto ajuda
if not exist "%PY%" (
  echo Ambiente ainda nao instalado. Rode primeiro:  .\tcc instalar
  exit /b 1
)
if /i "%CMD%"=="demo" goto demo
if /i "%CMD%"=="feira" goto feira
if /i "%CMD%"=="real" goto real
if /i "%CMD%"=="testes" goto testes
echo Comando desconhecido: %CMD%
echo.
goto ajuda

:demo
"%PY%" iniciar.py --velocidade 5%RESTO%
exit /b %errorlevel%

:feira
if "%RESTO%"=="" (
  echo Informe o PIN do Painel das Maquinas, de 4 a 8 digitos. Exemplo:  .\tcc feira 4821
  exit /b 1
)
"%PY%" iniciar.py --velocidade 5 --pin%RESTO%
exit /b %errorlevel%

:real
"%PY%" iniciar.py%RESTO%
exit /b %errorlevel%

:testes
"%PY%" -m unittest%RESTO%
exit /b %errorlevel%

:instalar
if not exist "%PY%" (
  echo Criando o ambiente em .venv ...
  where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
  if not exist "%PY%" (
    echo Nao consegui criar o .venv. O Python 3 esta instalado e no PATH?
    exit /b 1
  )
)
"%PY%" -m pip install -r requirements.txt
exit /b %errorlevel%

:ajuda
echo Uso:  .\tcc COMANDO  (PowerShell)    tcc COMANDO  (cmd)    ./tcc.cmd COMANDO  (Git Bash)
echo.
echo   instalar        cria o .venv e instala as dependencias (uma vez por computador)
echo   demo            sobe tudo, 5x mais rapido; painel so neste computador
echo   feira PIN       igual ao demo, com o painel liberado no tablet com esse PIN
echo   real            sobe tudo em tempo real (para ensaios com pecas/h)
echo   testes          roda os testes automaticos
echo.
echo Opcoes extras vao direto para o iniciar.py. Ex.:  .\tcc demo --cenario melhoria
echo Supervisorio: http://localhost:8000    Painel das Maquinas: http://localhost:8001
exit /b 0

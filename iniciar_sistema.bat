@echo off
title GospelFlix - Servidor e Túnel
color 0A

:: Define o caminho para o Python local
set PYTHON_EXE=.\Python\python.exe

echo [1/3] Verificando e instalando dependencias (Flask)...
"%PYTHON_EXE%" -m pip install flask --quiet

echo [2/3] Iniciando o servidor Flask na porta 9010...
:: O cmd /k ajuda a segurar a tela caso ocorra algum outro erro no código
start "GospelFlix - Servidor Web" cmd /k "%PYTHON_EXE%" app.py

:: Aguarda 5 segundos para garantir que o servidor subiu antes de criar o túnel
timeout /t 5 /nobreak >nul

echo [3/3] Iniciando o Cloudflare Tunnel na porta 9010...
start "GospelFlix - Cloudflare Tunnel" "cloudflared.exe" tunnel --url http://127.0.0.1:9010

echo.
echo Tudo pronto. Verifique a janela do Cloudflare para pegar o link de acesso externo (.trycloudflare.com).
pause
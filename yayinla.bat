@echo off
rem Dakik'i internete açar: uygulama + Cloudflare hızlı tüneli.
rem Açılan pencerede "https://....trycloudflare.com" adresini ara; telefonda onu aç.
rem Pencereyi kapatınca yayın durur. Adres her açılışta değişir.
cd /d "%~dp0"
start "Dakik sunucu" /min python -m app.server --no-browser
timeout /t 4 /nobreak >nul
tools\bin\cloudflared\cloudflared.exe tunnel --no-autoupdate --url http://127.0.0.1:8765
pause

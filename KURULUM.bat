@echo off
setlocal
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
echo [1/3] Sanal ortam hazirlaniyor...
if not exist "%PY%" (
  where py >nul 2>nul && (py -3 -m venv .venv) || (python -m venv .venv)
)
if not exist "%PY%" (
  echo Python bulunamadi. python.org adresinden Python 3.10+ kurun ^("Add to PATH" isaretli^).
  pause
  exit /b 1
)
echo [2/3] Paketler kuruluyor...
"%PY%" -m pip install -r requirements.txt
if not errorlevel 1 goto ok

echo.
echo Indirme basarisiz. Sirket aginin SSL denetimi olabilir; Windows'un guvendigi sertifikalarla tekrar deneniyor...
"%PY%" tools\windows_sertifikalari.py .venv\sertifikalar.pem
if errorlevel 1 goto trusted
"%PY%" -m pip install --cert .venv\sertifikalar.pem -r requirements.txt
if errorlevel 1 goto trusted
rem Sonraki pip komutlari da ayni sertifikalari kullansin (sadece bu sanal ortam icin)
"%PY%" -m pip config --site set global.cert "%CD%\.venv\sertifikalar.pem" >nul
goto ok

:trusted
echo.
echo Sirkette onceden kullanilan yontemle (--trusted-host) tekrar deneniyor...
"%PY%" -m pip install --trusted-host pypi.org --trusted-host files.pythonhosted.org -r requirements.txt
if errorlevel 1 goto fail
goto ok

:fail
echo.
echo Paket kurulumu basarisiz.
echo  - Sirket proxy'si gerekiyorsa once: set HTTPS_PROXY=http://proxy:port  sonra KURULUM.bat
echo  - Olmazsa BT'den Python paketleri (pypi.org, files.pythonhosted.org) icin erisim isteyin.
pause
exit /b 1

:ok
echo.
echo Taranmis PDF'ler icin Windows OCR paketleri kuruluyor (istege bagli)...
set EXTRA=
if exist .venv\sertifikalar.pem set EXTRA=--cert .venv\sertifikalar.pem
"%PY%" -m pip install %EXTRA% -r requirements-ocr.txt >nul 2>nul
if errorlevel 1 "%PY%" -m pip install --trusted-host pypi.org --trusted-host files.pythonhosted.org -r requirements-ocr.txt >nul 2>nul
if errorlevel 1 (echo   OCR paketleri kurulamadi; taranmis PDF'lerde arama yapilamaz. Diger her sey calisir.) else (echo   OCR paketleri hazir.)
echo [3/3] Tarayici kontrolu: config.yaml varsayilani Microsoft Edge (ek indirme gerekmez).
echo Edge yoksa su komutla Chromium indirilebilir: %PY% -m playwright install chromium
if not exist config.yaml copy config.ornek.yaml config.yaml >nul
echo.
echo Kurulum tamam. BASLAT.bat ile acin.
pause

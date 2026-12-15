@echo off
setlocal
cd /d "%~dp0"
set PY=.venv\Scripts\python.exe
if not exist "%PY%" (
  echo Once KURULUM.bat calistirin.
  pause
  exit /b 1
)
echo [1/4] Paketleme araci (PyInstaller) kuruluyor...
"%PY%" -m pip install pyinstaller >nul 2>nul
if errorlevel 1 "%PY%" -m pip install --trusted-host pypi.org --trusted-host files.pythonhosted.org pyinstaller
"%PY%" -c "import PyInstaller" 2>nul
if errorlevel 1 goto fail

echo [2/4] Paketleniyor (birkac dakika surebilir)...
if exist dist\TETS-Portal rmdir /s /q dist\TETS-Portal
"%PY%" -m PyInstaller --noconfirm --clean TETS-Portal.spec
if errorlevel 1 goto fail

set OUT=dist\TETS-Portal
echo [3/4] Ayar dosyalari ve kullanim notu ekleniyor...
copy /y config.ornek.yaml "%OUT%\" >nul
if exist config.yaml (copy /y config.yaml "%OUT%\config.yaml" >nul) else (copy /y config.ornek.yaml "%OUT%\config.yaml" >nul)
if exist assets xcopy /e /i /y /q assets "%OUT%\assets" >nul
copy /y KULLANIM.txt "%OUT%\" >nul

echo [4/4] Tamam.
echo.
echo Paket hazir: %CD%\%OUT%
echo Bu klasorun TAMAMINI (TETS-Portal.exe + _internal + config.yaml ...) ortak klasore kopyalayin.
explorer "%OUT%"
pause
exit /b 0

:fail
echo.
echo Paketleme basarisiz. Yukaridaki hata mesajinin fotografini iletin.
pause
exit /b 1

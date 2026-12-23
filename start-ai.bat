@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
  echo Python 3 is not installed or the Python Launcher is missing.
  echo Install Python 3.12 from https://www.python.org/downloads/windows/
  echo During installation, enable the Python Launcher option.
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Creating the AI virtual environment...
  py -3 -m venv .venv
  if errorlevel 1 goto failed
)

echo Installing or checking required packages...
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto failed

if not exist ".env" (
  echo Creating private local configuration...
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$bytes=New-Object byte[] 48; $rng=[Security.Cryptography.RandomNumberGenerator]::Create(); $rng.GetBytes($bytes); $secret=[Convert]::ToBase64String($bytes); @('MYAI_SESSION_SECRET='+$secret,'MYAI_HTTPS_ONLY=false','MYAI_DATA_DIR='+$env:LOCALAPPDATA+'\AI\data','MYAI_UPLOAD_DIR=D:\AI\uploads','LM_STUDIO_BASE_URL=http://127.0.0.1:1234/v1','LM_STUDIO_MODEL=') | Set-Content -Encoding ascii '.env'"
  if errorlevel 1 goto failed
)

rem Keep the session signing key outside the project so code updates do not log users out.
if not exist "%LOCALAPPDATA%\AI" mkdir "%LOCALAPPDATA%\AI"
if not exist "%LOCALAPPDATA%\AI\session_secret" (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "$secret=''; if(Test-Path '.env'){ $line=Get-Content '.env' | Where-Object { $_ -match '^MYAI_SESSION_SECRET=' } | Select-Object -First 1; if($line){$secret=$line.Substring('MYAI_SESSION_SECRET='.Length)} }; if([string]::IsNullOrWhiteSpace($secret)){ $bytes=New-Object byte[] 48; $rng=[Security.Cryptography.RandomNumberGenerator]::Create(); $rng.GetBytes($bytes); $secret=[Convert]::ToBase64String($bytes) }; [IO.File]::WriteAllText((Join-Path $env:LOCALAPPDATA 'AI\session_secret'),$secret,[Text.Encoding]::ASCII)"
  if errorlevel 1 goto failed
)
set /p "MYAI_SESSION_SECRET="<"%LOCALAPPDATA%\AI\session_secret"
if not defined MYAI_SESSION_SECRET (
  echo Could not load the persistent session key.
  goto failed
)

if not exist "%LOCALAPPDATA%\AI\data" mkdir "%LOCALAPPDATA%\AI\data"
if not exist "D:\AI\uploads" mkdir "D:\AI\uploads"

echo.
echo Starting your private AI server...
echo On this PC: http://127.0.0.1:8010
echo On your home network: http://192.168.1.44:8010
echo Keep this window open while using AI.
echo LAN mode: session cookies are configured for local HTTP access.
set "MYAI_HTTPS_ONLY=false"
echo.
".venv\Scripts\python.exe" -m uvicorn backend.main:app --host 0.0.0.0 --port 8010
goto end

:failed
echo.
echo Setup failed. Copy the error text and send it in ChatGPT.
pause
exit /b 1

:end
pause

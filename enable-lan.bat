@echo off
setlocal

net session >nul 2>&1
if not "%errorlevel%"=="0" (
  echo Windows will ask for administrator permission to allow MyAI on your private home network.
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
  exit /b
)

echo Adding a firewall rule limited to your local subnet and Private network profile...
netsh advfirewall firewall add rule name="MyAI LAN 8010" dir=in action=allow protocol=TCP localport=8010 remoteip=localsubnet profile=private
if errorlevel 1 (
  echo.
  echo Could not add the firewall rule. Check that Windows Firewall is enabled.
  pause
  exit /b 1
)

echo.
echo Done. MyAI can now accept connections from devices on your private local network.
echo Start MyAI and open http://192.168.1.44:8010 on your phone.
pause

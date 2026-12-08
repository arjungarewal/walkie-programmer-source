@echo off
rem Creates a Desktop shortcut "Walkie Programmer" pointing at this folder's app.
set "HERE=%~dp0"
if exist "%HERE%python\pythonw.exe" (
  set "TARGET=%HERE%python\pythonw.exe"
  set "ARGS=-m walkie_programmer"
) else (
  set "TARGET=%HERE%WalkieProgrammer.exe"
  set "ARGS="
)
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([Environment]::GetFolderPath('Desktop')+'\Walkie Programmer.lnk'); $s.TargetPath='%TARGET%'; $s.Arguments='%ARGS%'; $s.WorkingDirectory='%HERE%'; if (Test-Path '%HERE%WalkieProgrammer.ico') { $s.IconLocation='%HERE%WalkieProgrammer.ico' }; $s.Save(); Write-Host 'Shortcut created on the Desktop.'"
pause

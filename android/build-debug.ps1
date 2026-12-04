# Build from PowerShell (the app's Terminal panel). Uses Android Studio's bundled JDK: the Temurin JDK 17 on this
# PC cannot open NIO pipes, and JVMs started from the assistant's tool shells cannot either, so Gradle runs here.
# Usage:  .\build-debug.ps1                         -> :app:assembleDebug
#         .\build-debug.ps1 ":app:testDebugUnitTest"
#         .\build-debug.ps1 ":app:assembleDebug --info"
# Full output (stdout then stderr, with stack traces) goes to build\last-build.log; the tail is echoed.
param([string]$Tasks = ":app:assembleDebug")
$jbr = "C:\Program Files\Android\Android Studio\jbr"
if (Test-Path "$jbr\bin\java.exe") { $env:JAVA_HOME = $jbr }
$root = $PSScriptRoot
# Logs go next to the build outputs, outside OneDrive (which locks files it is syncing).
$logDir = "$env:USERPROFILE\.walkie-programmer-build"
New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$log = "$logDir\last-build.log"
$err = "$logDir\last-build.err.log"
Write-Host "JAVA_HOME=$env:JAVA_HOME"
Write-Host "gradlew $Tasks --console=plain --stacktrace  (log: $log)"
$p = Start-Process -FilePath "$root\gradlew.bat" -ArgumentList "$Tasks --console=plain --stacktrace" `
    -WorkingDirectory $root -NoNewWindow -Wait -PassThru -RedirectStandardOutput $log -RedirectStandardError $err
if (Test-Path $err) { Get-Content $err | Add-Content $log; Remove-Item $err }
Get-Content $log -Tail 25
"EXIT CODE: $($p.ExitCode)" | Add-Content $log
Write-Host "EXIT CODE: $($p.ExitCode)"

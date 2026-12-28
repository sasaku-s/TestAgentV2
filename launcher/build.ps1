$ErrorActionPreference='Stop'
$project=Split-Path $PSScriptRoot
$compiler="$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"
& $compiler /nologo /target:winexe /codepage:65001 /optimize+ /reference:System.Drawing.dll /reference:System.Windows.Forms.dll "/win32icon:$PSScriptRoot\star.ico" "/out:$project\TestAgentV2.exe" "$PSScriptRoot\Launcher.cs" "$PSScriptRoot\EnvironmentCheck.cs"
if($LASTEXITCODE){throw "Build failed"}

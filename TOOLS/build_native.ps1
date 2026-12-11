param([Parameter(Mandatory=$true)][string]$Source, [Parameter(Mandatory=$true)][string]$Output, [switch]$Dll)
$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$vs = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $vs) { throw 'Visual Studio C++ Build Tools not found' }
$cmd = Join-Path $vs 'Common7\Tools\VsDevCmd.bat'
$mode = if ($Dll) { '/LD' } else { '' }
$subsystem = if ($Dll) { 'WINDOWS' } else { 'CONSOLE' }
$object = [IO.Path]::ChangeExtension($Output, '.obj')
$command = 'call "{0}" -arch=x64 -host_arch=x64 >nul && cl /nologo /W4 /EHsc /O1 /DNDEBUG {3} "{1}" /Fe:"{2}" /Fo:"{4}" /link /SUBSYSTEM:{5} advapi32.lib' -f $cmd, $Source, $Output, $mode, $object, $subsystem
& cmd.exe /d /s /c $command
if ($LASTEXITCODE -ne 0) { throw "Build failed: $LASTEXITCODE" }

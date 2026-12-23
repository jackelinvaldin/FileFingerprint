param([string]$Compiler = $env:ISCC, [switch]$OfflineFrontend)
$ErrorActionPreference='Stop'
Push-Location (Join-Path $PSScriptRoot '..')
try {
  $env:PYTHONUTF8='1'
  $version=(Get-Content -Raw './frontend/package.json' | ConvertFrom-Json).version
  if ((Get-Content -Raw './packaging/setup.iss') -notmatch ('#define AppVersion "'+[regex]::Escape($version)+'"')){throw '安装包与界面版本不一致'}
  if ((Get-Content -Raw './app/server.py') -notlike "*version='$version'*"){throw '后端与界面版本不一致'}
  & '.venv/Scripts/python.exe' 'tools/release_notes.py' '--check'
  if($LASTEXITCODE -ne 0){throw '请先在 tools/release_notes.py 中补充本版重要改动'}
  if (-not $Compiler) {
    $Compiler = @('packaging\InnoSetup\ISCC.exe',"$env:LOCALAPPDATA\Programs\Inno Setup 7\ISCC.exe","$env:ProgramFiles\Inno Setup 7\ISCC.exe","$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
  }
  if (-not $Compiler) {throw '请使用 -Compiler 指定 Inno Setup 的 ISCC.exe 路径'}
  & '.venv/Scripts/python.exe' -m pytest -q tests
  if($LASTEXITCODE -ne 0){throw '测试失败'}
  Push-Location 'frontend'
  try {
    if(-not $OfflineFrontend){npm.cmd ci --no-audit --no-fund; if($LASTEXITCODE -ne 0){throw '前端依赖安装失败'}}
    npm.cmd run build
    if($LASTEXITCODE -ne 0){throw '前端构建失败'}
  } finally {Pop-Location}
  & '.venv/Scripts/python.exe' -m PyInstaller --noconfirm --clean --windowed --name FileFingerprint --icon packaging/app.ico --add-data 'packaging/app.ico;.' --add-data 'frontend/dist;web' --add-data 'docs;licenses' --add-data 'models;models' --collect-binaries onnxruntime --hidden-import onnxruntime.capi.onnxruntime_pybind11_state --collect-all imagehash --collect-all webview --collect-all pythonnet --collect-all clr_loader --hidden-import clr --hidden-import uvicorn.logging --hidden-import uvicorn.loops.auto --hidden-import uvicorn.protocols.http.h11_impl --hidden-import uvicorn.protocols.websockets.auto --hidden-import uvicorn.lifespan.on launcher.py
  if($LASTEXITCODE -ne 0){throw '程序打包失败'}
  & $Compiler 'packaging/setup.iss'
  if($LASTEXITCODE -ne 0){throw '安装包构建失败'}
  & '.venv/Scripts/python.exe' 'tools/release_notes.py'
  if($LASTEXITCODE -ne 0){throw '内容更新表生成失败'}
} finally {Pop-Location}

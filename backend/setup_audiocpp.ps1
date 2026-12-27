#Requires -Version 5.1
<#
.SYNOPSIS
  Installs audio.cpp (pinned release) + models into <Dest>\bin and <Dest>\models,
  then verifies the CLI runs. Idempotent: existing files are kept.
  Copy this script into a project (e.g. lyric-video\backend\ or meeting-minutes\mcp-server\)
  and run it once after cloning/installing that project; the default Dest is
  <script folder>\audiocpp\, which the project scripts look for first.
  Without this install the projects' existing (Python) pipelines still work;
  only the audiocpp_* trial/integration scripts need it. In meeting-minutes,
  server.py's backend="audiocpp" spawns audiocpp_server from this install on
  demand (or set AUDIOCPP_SERVER_URL to a server you run yourself).
.EXAMPLE
  powershell -ExecutionPolicy Bypass -File .\setup_audiocpp.ps1
  powershell -ExecutionPolicy Bypass -File .\setup_audiocpp.ps1 -Dest C:\path\to\audiocpp -Models htdemucs_q8_0,qwen3_asr_0_6b_q8_0
  powershell -ExecutionPolicy Bypass -File .\setup_audiocpp.ps1 -ConvertMms   # also GGUF-convert the MMS aligner (local-only, CC-BY-NC)
  (Bypass is needed once on default Windows execution policy; or Set-ExecutionPolicy RemoteSigned -Scope CurrentUser.)
#>
param(
    [string]$Dest = (Join-Path $PSScriptRoot "audiocpp"),
    [string[]]$Models = @("htdemucs_q8_0", "qwen3_asr_1_7b_q8_0", "nemotron_3_diar_q8_0", "mms_forced_aligner_300m_safetensors"),
    [switch]$ConvertMms
)

$Version = "0.9.9"
$Base = "https://github.com/0xShug0/audio.cpp/releases/download/v$Version"
$BinDir = Join-Path $Dest "bin"
$CpuBinDir = Join-Path $Dest "bin-cpu"
$ModelsDir = Join-Path $Dest "models"
$Cli = Join-Path $BinDir "audiocpp_cli.exe"

function Install-Bin($zipName, $target) {
    $exe = Join-Path $target "audiocpp_cli.exe"
    if (Test-Path $exe) { Write-Host "bin ok (skip): $target"; return }
    $zip = Join-Path $Dest $zipName
    New-Item -ItemType Directory -Force $target | Out-Null
    Write-Host "downloading $zipName ..."
    curl.exe -L --fail -o $zip "$Base/$zipName"
    if ($LASTEXITCODE -ne 0) { throw "download failed: $zipName" }
    Expand-Archive $zip $target -Force
    Remove-Item $zip -ErrorAction SilentlyContinue
}

New-Item -ItemType Directory -Force $Dest | Out-Null
Install-Bin "audio-v$Version-bin-windows-x64-vulkan-portable.zip" $BinDir
Install-Bin "audio-v$Version-bin-windows-x64-cpu-portable.zip" $CpuBinDir

$manager = Join-Path $BinDir "tools\model_manager_v2.py"
$specs = Join-Path $BinDir "model_specs"
foreach ($m in $Models) {
    Write-Host "model: $m"
    python $manager --specs-dir $specs install $m --models-root $ModelsDir
    if ($LASTEXITCODE -ne 0) { throw "model install failed: $m" }
}

if ($ConvertMms) {
    $src = Join-Path $ModelsDir "mms-300m-1130-forced-aligner\model.safetensors"
    $outDir = Join-Path $ModelsDir "MMS-Forced-Aligner-GGUF"
    $out = Join-Path $outDir "mms-forced-aligner-q8_0.gguf"
    if ((Test-Path $src) -and -not (Test-Path $out)) {
        New-Item -ItemType Directory -Force $outDir | Out-Null
        & (Join-Path $BinDir "audiocpp_gguf.exe") `
            --input $src `
            --root (Join-Path $ModelsDir "mms-300m-1130-forced-aligner") `
            --family mms_forced_aligner `
            --model-spec (Join-Path $specs "mms_forced_aligner.json") `
            --output $out --type q8_0 --overwrite
        if ($LASTEXITCODE -ne 0) { throw "MMS GGUF conversion failed" }
    }
    Write-Host "MMS aligner GGUF: $out (local-only file; do not redistribute)"
}

Write-Host "`n--- verify ---"
& $Cli --list-devices
$loaders = & $Cli --list-loaders --json 2>$null
foreach ($fam in @("htdemucs", "mms_forced_aligner", "qwen3_asr", "crisperwhisper", "nemotron_3_diar")) {
    if ("$loaders" -match $fam) { Write-Host "loader ok: $fam" } else { Write-Warning "loader missing: $fam" }
}
Write-Host "`nInstalled to $Dest"
Write-Host "Project scripts resolve in order: AUDIOCPP_BIN/AUDIOCPP_MODELS env, then <project>\audiocpp\, then dev trial folder."
Write-Host "If no Vulkan device is listed above, the scripts fall back to --backend cpu automatically."

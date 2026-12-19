$ErrorActionPreference='Stop'
Set-Location $PSScriptRoot
$exe=Join-Path $PSScriptRoot 'bin\PaperEdit\PaperEdit.exe'
$testfile=Join-Path $PSScriptRoot 'bin\PaperEdit\_internal\tmp\selftest.txt'
$start=Get-Date
$process=Start-Process -FilePath $exe -WorkingDirectory $PSScriptRoot -ArgumentList '--self-test' -WindowStyle Hidden -PassThru
if (!$process.WaitForExit(90000)) {throw "测试没有按时完成，进程 $($process.Id)"}
if (!(Test-Path -LiteralPath $testfile) -or (Get-Item -LiteralPath $testfile).LastWriteTime -lt $start) {throw '缺少自检结果'}
Get-Content -LiteralPath $testfile
if ($process.ExitCode -ne 0 -or (Get-Content -LiteralPath $testfile -Raw) -ne 'OK') {throw '自检失败'}
$ws=New-Object -ComObject WScript.Shell
$lnk=$ws.CreateShortcut((Join-Path $PSScriptRoot '纸上 PDF 编辑器.lnk'))
$lnk.TargetPath=$exe
$lnk.WorkingDirectory=$PSScriptRoot
$lnk.Description='纸上 PDF 编辑器 · 本地文字、图片与扫描件编辑'
$lnk.IconLocation="$PSScriptRoot\paper.ico,0" 
$lnk.Save()
Write-Output $lnk.TargetPath
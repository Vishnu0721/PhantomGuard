param([string]$Pptx, [string]$OutDir)
New-Item -ItemType Directory -Force -Path $OutDir | Out-Null
$app = New-Object -ComObject PowerPoint.Application
$pres = $app.Presentations.Open($Pptx, $true, $false, $false)
$i = 1
foreach ($s in $pres.Slides) {
    $s.Export((Join-Path $OutDir ("slide{0}.png" -f $i)), "PNG", 1600, 900)
    $i++
}
$pres.SaveCopyAs((Join-Path (Split-Path $Pptx) "ShelfTruth_Round1_Submission.pdf"), 32)
$pres.Close()
$app.Quit()

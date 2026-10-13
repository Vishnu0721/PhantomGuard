param([string]$Pptx, [string]$OutDir, [string]$Prefix = "s")
New-Item -ItemType Directory -Force $OutDir | Out-Null
$app = New-Object -ComObject PowerPoint.Application
$pres = $app.Presentations.Open($Pptx, -1, 0, 0)
for ($i = 1; $i -le $pres.Slides.Count; $i++) {
    $pres.Slides.Item($i).Export("$OutDir\$Prefix$i.png", "PNG", 1280, 720)
}
$pres.Close()
$app.Quit()

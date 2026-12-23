
$ErrorActionPreference = "Stop"

Set-Location $PSScriptRoot

$pubspec = Join-Path $PSScriptRoot "pubspec.yaml"
$original = [System.IO.File]::ReadAllBytes($pubspec)
$content = [System.IO.File]::ReadAllText($pubspec)

$webContent = $content

$outputDir = Join-Path $PSScriptRoot "build\web_public"

if (Test-Path $outputDir) {
    throw "build/web_public already exists. Rename it before rebuilding."
}

try {
    Write-Host "Preparing Web configuration..." -ForegroundColor Cyan

    [System.IO.File]::WriteAllText($pubspec, $webContent)

    flutter build web --release --no-pub --no-web-resources-cdn --output "$outputDir"

    if ($LASTEXITCODE -ne 0) {
        throw "Flutter Web build failed."
    }

    $privateAssets = @(
        Get-ChildItem $outputDir -Recurse -File |
        Where-Object {
            $_.Extension -in @(".onnx", ".wav", ".mp3", ".flac", ".m4a", ".gguf", ".safetensors", ".pem", ".key") -or
            $_.FullName -match '[\\/](voice|voice_test)[\\/]'
        }
    )

    if ($privateAssets.Count -gt 0) {
        $privateAssets | Select-Object FullName
        throw "Private Voice AI assets found in Web build."
    }

    Write-Host "Web build completed." -ForegroundColor Green
    Write-Host "No matching private Voice AI assets found." -ForegroundColor Green

    $size = (
        Get-ChildItem $outputDir -Recurse -File |
        Measure-Object -Property Length -Sum
    ).Sum

    Write-Host ("Web size: {0:N2} MiB" -f ($size / 1MB))
}
finally {
    [System.IO.File]::WriteAllBytes($pubspec, $original)

    Write-Host "Original pubspec.yaml restored." -ForegroundColor Green
}

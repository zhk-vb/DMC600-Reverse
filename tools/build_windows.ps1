param(
    [string]$Python = "python",
    [switch]$DirectoryPackage
)
$ErrorActionPreference = "Stop"
Push-Location (Join-Path $PSScriptRoot "..")
try {
    & $Python -c "import platform, struct, sys; sys.exit(sys.platform != 'win32' or platform.machine().upper() != 'AMD64' or struct.calcsize('P') != 8)"
    if ($LASTEXITCODE -ne 0) { throw "Build with 64-bit Python on Windows x64." }
    $packageMode = if ($DirectoryPackage) { "--onedir" } else { "--onefile" }
    & $Python -m PyInstaller --noconfirm --clean $packageMode --windowed --noupx `
        --name DMC600-Reverse-Windows-x64 `
        --collect-submodules bleak.backends.winrt `
        --add-data "samples/demo.csv:samples" src/meter_dashboard.py
    if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed with exit code $LASTEXITCODE." }
    if ($DirectoryPackage) {
        $packagePath = "dist/DMC600-Reverse-Windows-x64"
        Copy-Item -LiteralPath "LICENSE" -Destination $packagePath
        if (Test-Path -LiteralPath "dist/Third-party-notices.txt") {
            Copy-Item -LiteralPath "dist/Third-party-notices.txt" -Destination $packagePath
        }
        Compress-Archive -LiteralPath $packagePath -DestinationPath "$packagePath.zip" -Force
    }
} finally {
    Pop-Location
}

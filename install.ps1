[CmdletBinding()]
param(
    [switch]$AddToPath,
    [switch]$RemoveFromPath,
    [switch]$Force
)

$ErrorActionPreference = "Stop"

$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$bin = Join-Path $root "bin"
$scriptPath = $MyInvocation.MyCommand.Path

if (-not (Test-Path -LiteralPath $bin -PathType Container)) {
    throw "Directory not found: $bin"
}

$normalizedBin = $bin.TrimEnd('\')
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($null -eq $userPath) {
    $userPath = ""
}
$parts = @($userPath -split ';' | Where-Object { $_ -ne "" })

function Test-PathEntry {
    param(
        [string[]]$Entries,
        [string]$Target
    )
    foreach ($entry in $Entries) {
        if ($entry.TrimEnd('\') -ieq $Target) {
            return $true
        }
    }
    return $false
}

if ($RemoveFromPath) {
    if (-not (Test-PathEntry -Entries $parts -Target $normalizedBin)) {
        Write-Host "bin is not in the user PATH."
        return
    }
    $newParts = @($parts | Where-Object { $_.TrimEnd('\') -ine $normalizedBin })
    [Environment]::SetEnvironmentVariable("Path", ($newParts -join ';'), "User")
    Write-Host "Removed from user PATH: $bin"
    Write-Host "Open a new terminal for the change to take effect."
    return
}

if (-not $AddToPath) {
    Write-Host "PATH was not changed."
    Write-Host "To add '$bin' to the user PATH, run:"
    Write-Host "  powershell -ExecutionPolicy Bypass -File `"$scriptPath`" -AddToPath"
    return
}

if (Test-PathEntry -Entries $parts -Target $normalizedBin) {
    if (-not $Force) {
        Write-Host "Already in the user PATH: $bin"
        return
    }
    $parts = @($parts | Where-Object { $_.TrimEnd('\') -ine $normalizedBin })
}

$newPath = (@($parts) + $normalizedBin) -join ';'
[Environment]::SetEnvironmentVariable("Path", $newPath, "User")
Write-Host "Added to the user PATH: $bin"
Write-Host "Open a new terminal (or restart Zed), then run: opm"

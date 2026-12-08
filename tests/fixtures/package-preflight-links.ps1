# Test-only filesystem metadata adapter; it creates no real links or policy objects.
param([string]$Verifier, [string]$PackageDirectory, [string]$LinkedPath)
$ErrorActionPreference = 'Stop'
function Mark-TestLink($Item) {
    if ($Item.FullName -ne $LinkedPath) { return $Item }
    [pscustomobject]@{
        FullName = $Item.FullName
        Name = $Item.Name
        Extension = $Item.Extension
        Length = $Item.Length
        PSIsContainer = $Item.PSIsContainer
        Attributes = $Item.Attributes -bor [IO.FileAttributes]::ReparsePoint
    }
}
function Get-Item {
    param([string]$LiteralPath, [switch]$Force)
    Mark-TestLink (Microsoft.PowerShell.Management\Get-Item @PSBoundParameters)
}
function Get-ChildItem {
    param([string]$LiteralPath, [switch]$Force)
    foreach ($item in Microsoft.PowerShell.Management\Get-ChildItem @PSBoundParameters) {
        Mark-TestLink $item
    }
}
& $Verifier -PackageDirectory $PackageDirectory -PreflightOnly

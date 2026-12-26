# Read-only Windows preflight. No application is launched or closed.
[CmdletBinding()]
param(
    [string]$Master,
    [string[]]$Files = @(),
    [switch]$Separate,
    [ValidateRange(0,2147483647)][int]$ReserveMiB = 0,
    [ValidateRange(0,2147483647)][int]$WindowMiB = 0
)
$ErrorActionPreference = 'Stop'
function Resolve-BlenderTarget([string]$Path) {
    $file = Get-Item -LiteralPath $Path -ErrorAction Stop
    if ($file.PSIsContainer -or $file.Extension -ne '.blend') {throw "Expected an existing .blend file: $Path"}
    return $file.FullName
}
if (-not $Master -and -not $Files.Count) {throw 'Specify -Master or -Files.'}
$targets = [System.Collections.Generic.List[string]]::new()
if ($Master) {
    $Master = Resolve-BlenderTarget $Master
    $targets.Add($Master)
}
foreach ($path in $Files) {
    $full = Resolve-BlenderTarget $path
    if ($targets -notcontains $full) {$targets.Add($full)}
}
$windows = @(Get-Process -Name blender -ErrorAction SilentlyContinue | Where-Object { $_ -and $_.MainWindowHandle -and $_.MainWindowTitle })
$already = @()
$pending = @()
$busy = @()
foreach ($path in $targets) {
    $found = @($windows | Where-Object {
        ([string]$_.MainWindowTitle).IndexOf(('['+$path+']'), [System.StringComparison]::OrdinalIgnoreCase) -ge 0
    })
    if ($found.Count) {
        $already += $path
        if ($found.Responding -contains $false) { $busy += $path }
    } else { $pending += $path }
}
$os = Get-CimInstance -ClassName Win32_OperatingSystem
$physical = [math]::Floor($os.FreePhysicalMemory/1024)
$available = [math]::Min($physical, [math]::Floor($os.FreeVirtualMemory/1024))
if ($ReserveMiB -eq 0) {$ReserveMiB = [math]::Max(1536,[math]::Ceiling($os.TotalVisibleMemorySize/10240))}
if ($WindowMiB -eq 0) {
    $peak = ($windows | Measure-Object -Maximum -Property WorkingSet64).Maximum
    $WindowMiB = [math]::Max(1024,[math]::Ceiling($peak * 1.25 / 1MB))
}
$capacity = [math]::Max(0, [math]::Floor(($available-$ReserveMiB)/$WindowMiB))
$gpu = @()
$nv = Get-Command nvidia-smi.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if ($nv) {
    try {
        $gpu = @(& $nv.Source --query-gpu=memory.free --format=csv,noheader,nounits 2>$null |
            Where-Object {$_ -match '^\s*\d+\s*$'} | ForEach-Object {[int]$_})
    } catch { $gpu = @() }
}
$consider = @($pending)
if ($Master -and -not $Separate) { $consider = @($pending | Where-Object {$_ -eq $Master}) }
$next = $null
$decision = 'reuse'
if ($consider.Count) {
    if ($capacity -lt 1) { $decision = 'preview-or-reuse' }
    else {
        $next = $consider[0]
        $decision = 'one-then-recheck'
    }
}
if ($busy.Count) { $next = $null; $decision = 'check-busy-window' }
[pscustomobject]@{
    FreePhysicalMiB = $physical
    FreeVirtualMiB = [math]::Floor($os.FreeVirtualMemory/1024)
    NvidiaFreeMiB = $gpu
    ReserveMiB = $ReserveMiB
    WindowMiB = $WindowMiB
    EstimatedAdditionalWindows = $capacity
    VisibleBlenderWindows = $windows.Count
    AlreadyOpen = $already
    Busy = $busy
    Pending = $pending
    MasterFirst = [bool]($Master -and -not $Separate)
    EstimateExceeded = [bool]($consider.Count -gt $capacity)
    Decision = $decision
    Next = $next
}

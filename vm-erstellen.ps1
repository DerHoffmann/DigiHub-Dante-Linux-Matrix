#Requires -RunAsAdministrator
# Legt eine Hyper-V-VM fuer Debian mit Netzwerkbruecke ins LAN an.
param(
    [Parameter(Mandatory)][string]$Iso,
    [string]$Name = 'Inferno-Debian',
    [string]$Anschluss = 'Ethernet 3'
)
$ErrorActionPreference = 'Stop'

if (-not (Test-Path -LiteralPath $Iso -PathType Leaf)) { throw "ISO-Datei nicht gefunden: $Iso" }
$Iso = (Resolve-Path -LiteralPath $Iso).ProviderPath
if (Get-VM | Where-Object Name -eq $Name) { throw "Die VM '$Name' gibt es schon." }

$platte = Join-Path (Get-VMHost).VirtualHardDiskPath "$Name.vhdx"
if (Test-Path -LiteralPath $platte) { throw "Die Datei gibt es schon: $platte" }

# Vorhandene Bruecke an diesem LAN-Anschluss mitbenutzen, sonst neu anlegen.
$karte = Get-NetAdapter -Name $Anschluss
$switch = Get-VMSwitch -SwitchType External |
    Where-Object NetAdapterInterfaceDescription -eq $karte.InterfaceDescription |
    Select-Object -First 1
if (-not $switch) {
    Write-Host "Lege Netzwerkbruecke an '$Anschluss' an. Das LAN ist kurz unterbrochen."
    $switch = New-VMSwitch -Name 'Inferno-LAN' -NetAdapterName $Anschluss -AllowManagementOS $true
}

New-VM -Name $Name -Generation 2 -MemoryStartupBytes 4GB -NewVHDPath $platte -NewVHDSizeBytes 40GB -SwitchName $switch.Name | Out-Null
Set-VM -Name $Name -StaticMemory -ProcessorCount 4 -AutomaticCheckpointsEnabled $false
$dvd = Add-VMDvdDrive -VMName $Name -Path $Iso -Passthru
Set-VMFirmware -VMName $Name -SecureBootTemplate MicrosoftUEFICertificateAuthority -FirstBootDevice $dvd

Start-VM -Name $Name
vmconnect.exe localhost $Name
Write-Host "Die VM '$Name' laeuft an der Bruecke '$($switch.Name)'. Jetzt im neuen Fenster Debian installieren."

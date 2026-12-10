"""Inspect the Windows firewall policy for the ASIAIR probe executable."""

from __future__ import annotations

import hashlib
import subprocess
import sys
from pathlib import Path


def probe_executable() -> Path:
    executable = Path(sys.executable)
    return executable.with_name("python.exe") if executable.name.lower() == "pythonw.exe" else executable


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _settings() -> str:
    executable = str(probe_executable())
    prefix = "StarParty-ASIAIR-" + hashlib.sha256(executable.casefold().encode()).hexdigest()[:12]
    return f"$exe={_literal(executable)}; $prefix={_literal(prefix)};"


SCOPED_BLOCK = """
function Is-DiscoveryBlock($ports, $addresses) {
  $ports.Protocol -in @('UDP','TCP') -and
    @($addresses.RemoteAddress).Count -eq 1 -and $addresses.RemoteAddress -contains 'LocalSubnet' -and
    @($ports.RemotePort | Where-Object { $_ -notin @('445','4400','4700','4720','5353') }).Count -eq 0
}
"""


CHECK = SCOPED_BLOCK + """
$active = @(Get-NetConnectionProfile | ForEach-Object {
  if ($_.NetworkCategory -eq 'DomainAuthenticated') { 'Domain' } else { [string]$_.NetworkCategory }
})
$profiles = @(Get-NetFirewallProfile -PolicyStore ActiveStore | Where-Object { $_.Enabled -eq 'True' -and $_.Name -in $active })
if (!$profiles.Count) { return }
$rules = @(Get-NetFirewallApplicationFilter -PolicyStore ActiveStore -Program $exe -ErrorAction SilentlyContinue |
           Get-NetFirewallRule | Where-Object Enabled -eq True | ForEach-Object {
  @{ Rule=$_; Ports=($_ | Get-NetFirewallPortFilter); Addresses=($_ | Get-NetFirewallAddressFilter) }
})
$checks = @(
  @{ Direction='Inbound'; Protocol='UDP'; Port='5353' },
  @{ Direction='Inbound'; Protocol='UDP'; Port='4720' },
  @{ Direction='Outbound'; Protocol='UDP'; Port='5353' },
  @{ Direction='Outbound'; Protocol='UDP'; Port='4720' },
  @{ Direction='Outbound'; Protocol='TCP'; Port='445' },
  @{ Direction='Outbound'; Protocol='TCP'; Port='4400' },
  @{ Direction='Outbound'; Protocol='TCP'; Port='4700' }
)
function Matches-Port($ports, $port) {
  if ('Any' -in $ports -or $port -in $ports) { return $true }
  foreach ($range in $ports) {
    if ($range -match '^([0-9]+)-([0-9]+)$' -and [int]$port -ge [int]$Matches[1] -and [int]$port -le [int]$Matches[2]) { return $true }
  }
  return $false
}
$needsAllow = $false
foreach ($profile in $profiles) {
  foreach ($check in $checks) {
    $allows = $false
    foreach ($entry in $rules) {
      $rule = $entry.Rule
      $ports = $entry.Ports
      if ([string]$rule.Direction -ne $check.Direction -or
          ([string]$rule.Profile -ne 'Any' -and $profile.Name -notin ([string]$rule.Profile -split ', *')) -or
          [string]$ports.Protocol -notin @('Any', $check.Protocol) -or
          !(Matches-Port $ports.RemotePort $check.Port)) { continue }
      if ($rule.Action -eq 'Block') {
        if ($rule.PolicyStoreSourceType -ne 'Local' -or !(Is-DiscoveryBlock $ports $entry.Addresses)) { 'managed'; return }
        $needsAllow = $true
      } elseif ($entry.Addresses.RemoteAddress -contains 'Any' -or $entry.Addresses.RemoteAddress -contains 'LocalSubnet') {
        $allows = $true
      }
    }
    $defaultBlock = ($check.Direction -eq 'Inbound' -and $profile.DefaultInboundAction -ne 'Allow') -or
                    ($check.Direction -eq 'Outbound' -and $profile.DefaultOutboundAction -eq 'Block')
    if ($check.Direction -eq 'Inbound' -and $profile.AllowInboundRules -eq 'False') { 'managed'; return }
    if ($defaultBlock -and !$allows) {
      if ($profile.AllowLocalFirewallRules -eq 'False') { 'managed'; return }
      $needsAllow = $true
    }
  }
}
if ($needsAllow) { 'firewall' }
"""


REPAIR = SCOPED_BLOCK + """
$scopedBlocks = @(Get-NetFirewallApplicationFilter -PolicyStore PersistentStore -Program $exe -ErrorAction SilentlyContinue |
  Get-NetFirewallRule | Where-Object { $_.Enabled -eq 'True' -and $_.Action -eq 'Block' } | Where-Object {
    Is-DiscoveryBlock ($_ | Get-NetFirewallPortFilter) ($_ | Get-NetFirewallAddressFilter)
  })
function Add-Rule($suffix, $direction, $protocol, $ports, $addresses) {
  $name = "$prefix-$suffix"
  $rule = Get-NetFirewallRule -Name $name -PolicyStore PersistentStore -ErrorAction SilentlyContinue
  if (!$rule) {
    New-NetFirewallRule -Name $name -DisplayName "Star Party ASIAIR $suffix" -Program $exe -Action Allow -Direction $direction -Protocol $protocol -RemotePort $ports -RemoteAddress $addresses -Profile Any | Out-Null
  } else {
    $rule | Enable-NetFirewallRule
  }
}
Add-Rule 'discovery-in' Inbound UDP @('4720','5353') @('LocalSubnet')
Add-Rule 'discovery-out' Outbound UDP @('4720','5353') @('LocalSubnet','224.0.0.251','255.255.255.255')
Add-Rule 'storage-out' Outbound TCP @('445','4400','4700') @('LocalSubnet')
$scopedBlocks | Disable-NetFirewallRule
"""


def status() -> str | None:
    from host.asiair.windows_equipment import powershell

    try:
        result = powershell(_settings() + CHECK, 3.5)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result if result in {"firewall", "managed"} else None


def repair() -> bool:
    from host.asiair.windows_equipment import powershell, powershell_command

    # The per-user installer has no elevated entry point. Run a fixed command
    # through Windows' RunAs verb so the user can approve it in UAC.
    if status() != "firewall":
        return False
    args = ", ".join(_literal(arg) for arg in powershell_command(_settings() + REPAIR)[1:])
    command = ("$p=Start-Process -FilePath (Join-Path $PSHOME 'powershell.exe') -Verb RunAs "
               f"-ArgumentList @({args}) -WindowStyle Hidden -Wait -PassThru; exit $p.ExitCode")
    try:
        powershell(command, 90)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return status() is None

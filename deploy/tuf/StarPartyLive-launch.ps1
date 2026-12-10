# Per-user logon launcher: keeps the StarPartyLive WSL supervisor running (restart on crash/exit).
$log = "$env:USERPROFILE\StarPartyLive\launcher.log"
while ($true) {
  Add-Content $log "$(Get-Date -Format o) starting wsl run.sh"
  & wsl.exe -d StarPartyLive -u root -- /opt/starparty/run.sh
  Add-Content $log "$(Get-Date -Format o) wsl exited rc=$LASTEXITCODE; restart in 15s"
  Start-Sleep -Seconds 15
}

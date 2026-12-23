# Brings the training drive back when it stops responding. Started as administrator by train_offline.py, which asks for a try by
# writing <Folder>\remount.request. It only touches the one drive it is given, never formats or repairs anything, and ends
# with the training.
param([string]$Folder, [int]$ParentPid, [string]$UsbId, [string]$Volume, [string]$Letter)
$req = Join-Path $Folder 'remount.request'; $log = Join-Path $Folder 'remount.log'
function Say($t) { Add-Content $log ("{0:HH:mm:ss} {1}" -f (Get-Date), $t) }
$Volume = $Volume.TrimEnd("\") + "\"
Say "ready for $UsbId, volume $Volume, letter $Letter"
while (Get-Process -Id $ParentPid -ErrorAction SilentlyContinue) {
  if (Test-Path $req) {
    $try = Get-Content $req -TotalCount 1
    Remove-Item $req -Force
    Say "try $try"
    if ([int]$try -gt 1) { Say ((pnputil /restart-device "$UsbId" | Out-String).Trim() -replace '\s+', ' '); Start-Sleep 6 }
    Say ((pnputil /scan-devices | Out-String).Trim() -replace '\s+', ' ')
    Start-Sleep 3
    # Windows normally gives the letter back by itself. If not, mount the same volume again.
    if (-not (Get-Volume -DriveLetter $Letter -ErrorAction SilentlyContinue)) { Say ("mount " + (mountvol "${Letter}:" $Volume 2>&1 | Out-String).Trim()) }
    Say "done"
  }
  Start-Sleep 1
}

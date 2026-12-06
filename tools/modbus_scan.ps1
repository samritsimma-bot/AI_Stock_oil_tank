# Read-only Modbus TCP scan (function 03 holding / 04 input). Never writes to the device.
# Usage: powershell -NoProfile -ExecutionPolicy Bypass -File modbus_scan.ps1 [-Ip 192.168.100.40] [-Units 1,2,3] [-Start 0] [-Count 10]
param(
  [string]$Ip = '192.168.100.40',
  [int]$Port = 502,
  [int[]]$Units = @(1, 2, 3, 4, 5),
  [int]$Start = 0,
  [int]$Count = 10,
  [int]$TimeoutMs = 1500
)

$ExceptionText = @{
  1 = 'illegal function'; 2 = 'illegal data address'; 3 = 'illegal data value'
  4 = 'slave device failure'; 10 = 'gateway path unavailable'; 11 = 'gateway target did not respond'
}

function Read-Exact {
  param([System.IO.Stream]$Stream, [int]$Length)
  $buf = New-Object byte[] $Length
  $got = 0
  while ($got -lt $Length) {
    $n = $Stream.Read($buf, $got, $Length - $got)
    if ($n -le 0) { throw 'connection closed by device' }
    $got += $n
  }
  return ,$buf
}

function Invoke-ModbusRead {
  param([int]$Unit, [int]$Function)
  $client = New-Object System.Net.Sockets.TcpClient
  try {
    $ar = $client.BeginConnect($Ip, $Port, $null, $null)
    if (-not $ar.AsyncWaitHandle.WaitOne($TimeoutMs)) { throw 'connect timeout' }
    $client.EndConnect($ar)
    $stream = $client.GetStream()
    $stream.ReadTimeout = $TimeoutMs
    $tid = Get-Random -Minimum 1 -Maximum 65535
    [byte[]]$req = @(
      (($tid -shr 8) -band 0xFF), ($tid -band 0xFF), 0, 0, 0, 6,
      $Unit, $Function,
      (($Start -shr 8) -band 0xFF), ($Start -band 0xFF),
      (($Count -shr 8) -band 0xFF), ($Count -band 0xFF)
    )
    $stream.Write($req, 0, $req.Length)
    $head = Read-Exact $stream 7
    $len = [int]$head[4] * 256 + [int]$head[5]
    if ($len -lt 2 -or $len -gt 260) { throw "bad response length $len" }
    $body = Read-Exact $stream ($len - 1)
    if (([int]$body[0]) -band 0x80) {
      $code = [int]$body[1]
      $text = $ExceptionText[$code]
      if (-not $text) { $text = 'unknown' }
      return [pscustomobject]@{ Ok = $false; Message = "exception $code ($text)" }
    }
    $regs = New-Object 'System.Collections.Generic.List[int]'
    for ($i = 0; $i -lt [int]$body[1]; $i += 2) {
      $regs.Add([int]$body[2 + $i] * 256 + [int]$body[3 + $i])
    }
    return [pscustomobject]@{ Ok = $true; Regs = $regs.ToArray() }
  } catch [System.IO.IOException] {
    return [pscustomobject]@{ Ok = $false; Message = 'no response (timeout)' }
  } catch {
    return [pscustomobject]@{ Ok = $false; Message = $_.Exception.Message }
  } finally {
    $client.Close()
  }
}

function ConvertTo-Float {
  param([int]$Hi, [int]$Lo)
  [byte[]]$b = @(($Lo -band 0xFF), (($Lo -shr 8) -band 0xFF), ($Hi -band 0xFF), (($Hi -shr 8) -band 0xFF))
  $f = [BitConverter]::ToSingle($b, 0)
  if ([single]::IsNaN($f) -or [single]::IsInfinity($f)) { return '-' }
  $a = [math]::Abs([double]$f)
  if ($a -gt 1e7 -or ($a -ne 0 -and $a -lt 1e-4)) { return '-' }
  return $f.ToString('0.###')
}

Write-Host ("Modbus TCP read-only scan  {0}:{1}  start={2} count={3}" -f $Ip, $Port, $Start, $Count)
Write-Host ''
foreach ($unit in $Units) {
  foreach ($fc in 3, 4) {
    $name = if ($fc -eq 3) { 'holding' } else { 'input' }
    $label = 'unit {0,-3} FC{1:00} {2,-7}' -f $unit, $fc, $name
    $r = Invoke-ModbusRead -Unit $unit -Function $fc
    if (-not $r.Ok) {
      Write-Host ("{0} : {1}" -f $label, $r.Message) -ForegroundColor DarkGray
      continue
    }
    $vals = for ($i = 0; $i -lt $r.Regs.Length; $i++) { '[{0}]={1}' -f ($Start + $i), $r.Regs[$i] }
    Write-Host ("{0} : {1}" -f $label, ($vals -join '  ')) -ForegroundColor Green
    $pad = ' ' * $label.Length
    $abcd = @(); $cdab = @()
    for ($i = 0; $i + 1 -lt $r.Regs.Length; $i += 2) {
      $hi = $r.Regs[$i]; $lo = $r.Regs[$i + 1]
      $abcd += '[{0}]={1}' -f ($Start + $i), (ConvertTo-Float -Hi $hi -Lo $lo)
      $cdab += '[{0}]={1}' -f ($Start + $i), (ConvertTo-Float -Hi $lo -Lo $hi)
    }
    Write-Host ("{0}   float ABCD: {1}" -f $pad, ($abcd -join '  '))
    Write-Host ("{0}   float CDAB: {1}" -f $pad, ($cdab -join '  '))
  }
}
Write-Host ''
Write-Host 'Done. Take a screenshot of this window.'

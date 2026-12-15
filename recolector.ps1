$ErrorActionPreference = "Stop"
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$INGEST_URL = "https://radar-ves-gw.pages.dev/api/ingestar"
$TOKEN = "radar-ves-ds-2026"
$BINANCE_URL = "https://p2p.binance.com/bapi/c2c/v2/friendly/c2c/adv/search"

function Get-Top10($tradeType, $payType, $transAmount) {
  $payload = @{
    fiat = "VES"
    page = 1
    rows = 10
    tradeType = $tradeType
    asset = "USDT"
    countries = @()
    proMerchantAds = $false
    shieldMerchantAds = $false
    publisherType = "merchant"
    payTypes = @($payType)
    transAmount = [string]$transAmount
  } | ConvertTo-Json -Compress

  $res = Invoke-RestMethod -Uri $BINANCE_URL -Method Post -ContentType "application/json" -Body $payload -TimeoutSec 15
  $items = @()
  $pos = 1
  foreach ($item in $res.data) {
    $precio = [double]$item.adv.price
    if ($precio -gt 0) {
      $items += @{
        pos = $pos
        nick = $item.advertiser.nickName
        precio = $precio
        disp = [double]$item.adv.surplusAmount
        minBs = [double]$item.adv.minSingleTransAmount
        maxBs = [double]$item.adv.maxSingleTransAmount
        ordenesMes = [int]$item.advertiser.monthOrderCount
        tasaExito = [double]$item.advertiser.monthFinishRate
      }
      $pos++
    }
  }
  return ,$items
}

$ahora = Get-Date
$ts = [DateTimeOffset]::UtcNow.ToUnixTimeMilliseconds()
$horaVe = $ahora.ToString("HH:mm")

$bancos = @("BANCAMIGA", "MERCANTIL")
$montos = @(10000, 20000)
$registros = @()

foreach ($banco in $bancos) {
  foreach ($monto in $montos) {
    $venta = Get-Top10 "BUY" $banco $monto
    $compra = Get-Top10 "SELL" $banco $monto
    if ($venta.Count -gt 0 -and $compra.Count -gt 0) {
      $registros += @{
        ts = $ts
        horaVe = $horaVe
        banco = $banco
        monto = $monto
        compraTop10 = $compra
        ventaTop10 = $venta
      }
    }
  }
}

$body = @{ registros = $registros } | ConvertTo-Json -Depth 6 -Compress
$headers = @{ Authorization = "Bearer $TOKEN" }
$resp = Invoke-RestMethod -Uri $INGEST_URL -Method Post -Headers $headers -ContentType "application/json; charset=utf-8" -Body ([System.Text.Encoding]::UTF8.GetBytes($body))
Write-Output ("[{0}] Guardados: {1}" -f $horaVe, $resp.guardados)

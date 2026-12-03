# Hook Stop : bip deux tons si le tour qui vient de finir a duré plus de $MinSeconds.
# La durée est mesurée depuis la première entrée du transcript qui porte le même promptId
# que la dernière entrée (= début du tour).
param([int]$MinSeconds = 120)

try {
    $payload = [Console]::In.ReadToEnd() | ConvertFrom-Json
    $path = $payload.transcript_path
    if (-not $path -or -not (Test-Path -LiteralPath $path)) { exit 0 }

    $lines = [System.IO.File]::ReadAllLines($path)
    $idRe = '"promptId":"([^"]+)"'
    $tsRe = '"timestamp":"([^"]+)"'

    $promptId = $null
    for ($i = $lines.Length - 1; $i -ge 0; $i--) {
        $m = [regex]::Match($lines[$i], $idRe)
        if ($m.Success) { $promptId = $m.Groups[1].Value; break }
    }
    if (-not $promptId) { exit 0 }

    $start = $null
    foreach ($l in $lines) {
        if ($l.Contains($promptId)) {
            $t = [regex]::Match($l, $tsRe)
            if ($t.Success) { $start = [datetime]::Parse($t.Groups[1].Value).ToUniversalTime(); break }
        }
    }
    if (-not $start) { exit 0 }

    $elapsed = ([datetime]::UtcNow - $start).TotalSeconds
    if ($elapsed -ge $MinSeconds) {
        [console]::Beep(880, 250)
        [console]::Beep(1320, 400)
    }
} catch { }
exit 0

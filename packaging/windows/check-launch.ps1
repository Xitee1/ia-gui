param([Parameter(Mandatory)][string]$Executable)

# The COFF machine field follows the four-byte PE signature.
$stream = [IO.File]::OpenRead($Executable)
$reader = [IO.BinaryReader]::new($stream)
try {
    $stream.Position = 0x3c
    $stream.Position = $reader.ReadInt32() + 4
    if ($reader.ReadUInt16() -ne 0x8664) { throw "Expected an x64 executable." }
} finally {
    $reader.Dispose()
}

$app = Start-Process -FilePath $Executable -PassThru
try {
    $deadline = [DateTime]::UtcNow.AddSeconds(30)
    while ([DateTime]::UtcNow -lt $deadline) {
        $app.Refresh()
        if ($app.HasExited) { throw "The packaged app exited with code $($app.ExitCode)." }
        if ($app.MainWindowTitle -eq "ia-gui — Internet Archive uploader" -and $app.Responding) {
            Write-Host "The packaged x64 app opened a responsive window: $($app.MainWindowTitle)"
            return
        }
        Start-Sleep -Milliseconds 250
    }
    throw "The packaged app did not open a responsive main window within 30 seconds."
} finally {
    if (!$app.HasExited) { $app.Kill() }
    $app.Dispose()
}

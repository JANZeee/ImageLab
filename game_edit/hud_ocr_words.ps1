param([Parameter(Mandatory=$true)][string]$ImagePath, [string]$Language = "", [switch]$IncludeAngle, [switch]$StreamFrames)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.IRandomAccessStream,Windows.Storage.Streams,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null=[Windows.Media.Ocr.OcrResult,Windows.Foundation,ContentType=WindowsRuntime]
$taskMethod = [System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
    $_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetParameters().Count -eq 1 -and
    $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1'
} | Select-Object -First 1
function Unwrap($operation, [Type]$type) {
    $job = $taskMethod.MakeGenericMethod($type).Invoke($null, @($operation))
    $job.Wait()
    $job.Result
}
$engine=$null
if ($Language) {
    $lang=[Windows.Globalization.Language,Windows.Globalization,ContentType=WindowsRuntime]::new($Language)
    $engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage($lang)
}
if (!$engine) { $engine=[Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages() }
if (!$engine) {throw 'OCR language unavailable'}
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
$resolved=(Resolve-Path -LiteralPath $ImagePath).Path
do {
  if ($StreamFrames -and [Console]::ReadLine() -ne 'read') { break }
  if ($StreamFrames) {
    # A bitmap decoder can retain a cloned file handle even after stream disposal.
    $memory=[System.IO.MemoryStream]::new([System.IO.File]::ReadAllBytes($resolved), $false)
    $stream=[System.IO.WindowsRuntimeStreamExtensions]::AsRandomAccessStream($memory)
  } else {
    $file=Unwrap ([Windows.Storage.StorageFile]::GetFileFromPathAsync($resolved)) ([Windows.Storage.StorageFile])
    $stream=Unwrap ($file.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
  }
  try {
    $decoder=Unwrap ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
    $bitmap=Unwrap ($decoder.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
    try {
      $result=Unwrap ($engine.RecognizeAsync($bitmap)) ([Windows.Media.Ocr.OcrResult])
    } finally { $bitmap.Dispose() }
  } finally {
    $stream.Dispose()
    if ($StreamFrames) { $memory.Dispose() }
  }
  $lines = @(foreach ($line in $result.Lines) {
      ,@(foreach ($word in $line.Words) {
          $rect = $word.BoundingRect
          @{text = $word.Text; box = @([int]$rect.X, [int]$rect.Y, [int]($rect.X+$rect.Width), [int]($rect.Y+$rect.Height))}
      })
  })
  if ($IncludeAngle) {
      $json=ConvertTo-Json -InputObject @{lines=$lines;angle=[double]$result.TextAngle} -Depth 7 -Compress
  } else {
      $json=ConvertTo-Json -InputObject $lines -Depth 6 -Compress
  }
  [Console]::WriteLine($json)
  [Console]::Out.Flush()
} while ($StreamFrames)

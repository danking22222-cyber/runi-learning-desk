# My Moodle: converts one Word or PowerPoint file to PDF with the installed Office.
#   to-pdf.ps1 -Src <file> -Dst <file.pdf> [-Intent print|screen] [-PidFile <file>]
# The caller passes a temporary copy with a plain ASCII name, and enforces the timeout.
# -PidFile receives "<process name> <pid>" of an Office process started here, so the caller can stop
# exactly that one when the conversion hangs. An Office the student already has open is never closed.
# Exit codes: 0 done, 2 the conversion failed, 3 Office is not installed.
param(
    [Parameter(Mandatory = $true)][string]$Src,
    [Parameter(Mandatory = $true)][string]$Dst,
    [ValidateSet('print', 'screen')][string]$Intent = 'print',
    [string]$PidFile = ''
)
$ErrorActionPreference = 'Stop'
$ext = [IO.Path]::GetExtension($Src).ToLowerInvariant()
$isSlides = ($ext -eq '.ppt' -or $ext -eq '.pptx')
if ($isSlides) { $procName = 'POWERPNT'; $progId = 'PowerPoint.Application' }
else { $procName = 'WINWORD'; $progId = 'Word.Application' }

$before = @(Get-Process -Name $procName -ErrorAction SilentlyContinue | ForEach-Object { $_.Id })
# PowerPoint has a single instance: if one is already running we join it and must leave it running
$shared = $isSlides -and ($before.Count -gt 0)

$app = $null
$doc = $null
$oldSecurity = $null
$oldAlerts = $null
$code = 2
try {
    try { $app = New-Object -ComObject $progId }
    catch { [Console]::Error.WriteLine("no-office: $($_.Exception.Message)"); exit 3 }

    if ($PidFile -and -not $shared) {
        $new = @(Get-Process -Name $procName -ErrorAction SilentlyContinue | Where-Object { $before -notcontains $_.Id })
        if ($new.Count -eq 1) { Set-Content -LiteralPath $PidFile -Value "$procName $($new[0].Id)" -Encoding ascii }
    }

    $oldSecurity = $app.AutomationSecurity
    $app.AutomationSecurity = 3          # msoAutomationSecurityForceDisable: no macros
    $oldAlerts = $app.DisplayAlerts

    if ($isSlides) {
        $app.DisplayAlerts = 1           # ppAlertsNone
        # FileName, ReadOnly, Untitled, WithWindow. The "::password::" suffix makes a protected file fail instead of asking.
        $doc = $app.Presentations.Open("${Src}::nopassword::", -1, 0, 0)
        if ($Intent -eq 'screen') {
            $range = $doc.PrintOptions.Ranges.Add(1, $doc.Slides.Count)
            # Path, PDF, screen intent, no frame, handout order, slides, no hidden slides, range, all
            $doc.ExportAsFixedFormat($Dst, 2, 1, 0, 1, 1, 0, $range, 1, '', $false, $false, $false, $true, $false)
        }
        else {
            $doc.SaveAs($Dst, 32)        # ppSaveAsPDF
        }
    }
    else {
        $app.Visible = $false
        $app.DisplayAlerts = 0           # wdAlertsNone
        # Word lays out pages against the current printer, and a network or fax printer can add a minute per file.
        # Use the local PDF printer inside this Word only; the Windows default printer is not changed.
        try {
            [void][System.__ComObject].InvokeMember('FilePrintSetup', [Reflection.BindingFlags]::InvokeMethod, $null, $app.WordBasic,
                [object[]]@('Microsoft Print to PDF', 1), $null, $null, [string[]]@('Printer', 'DoNotSetAsSysDefault'))
        }
        catch {}
        # FileName, ConfirmConversions, ReadOnly, AddToRecentFiles, PasswordDocument (a wrong one fails instead of asking)
        $doc = $app.Documents.Open($Src, $false, $true, $false, 'no-password')
        $optimize = 0
        if ($Intent -eq 'screen') { $optimize = 1 }
        # OutputFileName, wdExportFormatPDF, OpenAfterExport, OptimizeFor
        $doc.ExportAsFixedFormat($Dst, 17, $false, $optimize)
    }
    if ((Test-Path -LiteralPath $Dst) -and ((Get-Item -LiteralPath $Dst).Length -gt 0)) { $code = 0 }
}
catch {
    [Console]::Error.WriteLine("convert: $($_.Exception.Message)")
}
finally {
    if ($null -ne $doc) {
        try { if ($isSlides) { $doc.Close() } else { $doc.Close(0) } } catch {}
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($doc)
    }
    if ($null -ne $app) {
        try { if ($null -ne $oldSecurity) { $app.AutomationSecurity = $oldSecurity } } catch {}
        try { if ($null -ne $oldAlerts) { $app.DisplayAlerts = $oldAlerts } } catch {}
        try {
            if ($isSlides) {
                # quit only our own PowerPoint, and not if the student opened something in it meanwhile
                if (-not $shared -and $app.Presentations.Count -eq 0) { $app.Quit() }
            }
            else {
                $noSave = 0              # wdDoNotSaveChanges; Word wants it by reference
                $app.Quit([ref]$noSave)
            }
        }
        catch {}
        [void][Runtime.InteropServices.Marshal]::ReleaseComObject($app)
    }
    [GC]::Collect()
    [GC]::WaitForPendingFinalizers()
}
exit $code

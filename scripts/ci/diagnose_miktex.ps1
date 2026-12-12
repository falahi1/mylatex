# Run by hand (not by the workflow) when a build on a runner fails in a way a laptop does not: prints what
# explained two such failures (nothing is asserted): (1) latexmk run in a folder named with non-ANSI characters, (2) what latexmk and Biber leave behind
# when a bibliography is removed. Never fails the job.
# For a GitHub Actions runner only: it uses RUNNER_TEMP and writes to C:\diag, so do not run it on a laptop.
# Needs MiKTeX and Perl on PATH. PowerShell 7 (pwsh).
$ErrorActionPreference = "Continue"
$jp = [string]::Concat([char]0x65E5, [char]0x672C)   # the two characters of the test folder name, as code points

function Show($title) { Write-Host "::group::$title" }
function Done { Write-Host "::endgroup::" }

Show "versions"
latexmk -v
pdflatex --version | Select-Object -First 2
biber --version
perl -v | Select-Object -First 3
Get-Command perl -All | ForEach-Object { $_.Source }
Write-Host "ACP: $([Globalization.CultureInfo]::CurrentCulture.TextInfo.ANSICodePage)"
foreach ($d in "C:", "D:") { fsutil 8dot3name query $d }
Done

# (1) a non-ANSI working folder, on the temp drive and on C:
foreach ($base in (Join-Path $env:RUNNER_TEMP "diag"), "C:\diag") {
    $cwd = Join-Path (Join-Path $base $jp) "src"
    New-Item -ItemType Directory -Force -Path $cwd | Out-Null
    Set-Content -Path (Join-Path $cwd "main.tex") -Value "\documentclass{article}`n\begin{document}`nHello.`n\end{document}`n" -Encoding ascii
    $out = Join-Path $base "out"
    Show "latexmk with a non-ANSI cwd under $base"
    Push-Location $cwd
    Write-Host "Perl's idea of the working folder:"
    perl -MCwd -e 'print Cwd::cwd(), chr(10)'
    latexmk -pdf -f -g -interaction=nonstopmode -file-line-error "-outdir=$out" main.tex 2>&1 | Select-Object -Last 40
    Write-Host "latexmk exit code: $LASTEXITCODE; main.log exists: $(Test-Path (Join-Path $out 'main.log'))"
    Pop-Location
    Done
}

# (2) a removed bibliography: the .fdb_latexmk and .blg after the rebuild
$dir = Join-Path $env:RUNNER_TEMP "diag-bib"
$out = Join-Path $dir "out"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
$biberDoc = "\documentclass{article}`n\usepackage[backend=biber]{biblatex}`n\addbibresource{refs.bib}`n\begin{document}`nA \cite{k}.`n\printbibliography`n\end{document}`n"
Set-Content -Path (Join-Path $dir "main.tex") -Value $biberDoc -Encoding ascii
Set-Content -Path (Join-Path $dir "refs.bib") -Value "@book{k, title={T}`n@oops`n" -Encoding ascii
Push-Location $dir
Show "biber with a broken .bib, first build"
latexmk -pdf -f -g -interaction=nonstopmode "-outdir=$out" main.tex 2>&1 | Select-Object -Last 30
Done
Set-Content -Path (Join-Path $dir "main.tex") -Value "\documentclass{article}`n\begin{document}`nA.`n\end{document}`n" -Encoding ascii
Show "build after the bibliography was removed"
latexmk -pdf -f -g -interaction=nonstopmode "-outdir=$out" main.tex 2>&1 | Select-Object -Last 30
Write-Host "---- main.fdb_latexmk"
Get-Content (Join-Path $out "main.fdb_latexmk")
Write-Host "---- main.blg"
Get-Content (Join-Path $out "main.blg")
Done
Pop-Location
exit 0

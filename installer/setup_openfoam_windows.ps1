<#
.SYNOPSIS
    KaioScale Recommended 1-Click External OpenFOAM v2412 Native Windows (MinGW) + Microsoft MPI Setup.
    Downloads official GPLv3 ESI OpenFOAM v2412 Windows MinGW installer and official Microsoft MPI externally.
    Requires ZERO WSL2, ZERO Ubuntu, ZERO Hyper-V, ZERO BIOS VT-x changes, and ZERO Windows reboot!
#>
param(
    [switch]$FromApp,
    [switch]$NonInteractive,
    [string]$AppExe = "",
    [string]$TargetLocalAppData = ""
)

$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls13
} catch {
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}
}

$BaseLocalAppData = if ($TargetLocalAppData) { $TargetLocalAppData } else { $env:LOCALAPPDATA }
$KaioDataDir = Join-Path $BaseLocalAppData "KaioScale"
$LogDir = Join-Path $KaioDataDir "logs"
$DownloadDir = Join-Path $KaioDataDir "setup_downloads"
New-Item -ItemType Directory -Force -Path $LogDir, $DownloadDir | Out-Null
$LogFile = Join-Path $LogDir "openfoam_setup.log"

try { Set-Content -Path $LogFile -Value "" -Encoding UTF8 -ErrorAction SilentlyContinue } catch {}

function Write-Log {
    param([string]$Msg, [string]$Level = "INFO")
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$ts] [$Level] $Msg"
    Write-Host $line
    try { Add-Content -Path $LogFile -Value $line -Encoding UTF8 -ErrorAction SilentlyContinue } catch {}
}

function Pause-IfInteractive {
    param([string]$PromptText = "Premi INVIO per chiudere")
    if (-not $NonInteractive) {
        try {
            Write-Host ""
            Read-Host $PromptText | Out-Null
        } catch {}
    }
}

function Download-FileReliable {
    param([string]$Url, [string]$DestPath, [string]$Label, [int64]$MinBytes = 1048576)
    Write-Log "Download $Label..."
    $curlExe = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curlExe) {
        & $curlExe.Source -fL --retry 3 --retry-delay 3 --connect-timeout 25 -o "$DestPath" "$Url"
        if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $DestPath) -and (Get-Item -LiteralPath $DestPath).Length -ge $MinBytes) {
            $mb = [math]::Round((Get-Item -LiteralPath $DestPath).Length / 1MB, 1)
            Write-Log "Download $Label completato ($mb MB)."
            return $true
        }
        Write-Log "curl.exe fallito (rc=$LASTEXITCODE), provo WebClient..." "WARN"
    }
    try {
        $wc = New-Object System.Net.WebClient
        $wc.Headers.Add("User-Agent", "KaioScale-Setup/2.0")
        $wc.DownloadFile($Url, $DestPath)
        if ((Test-Path -LiteralPath $DestPath) -and (Get-Item -LiteralPath $DestPath).Length -ge $MinBytes) {
            $mb = [math]::Round((Get-Item -LiteralPath $DestPath).Length / 1MB, 1)
            Write-Log "Download $Label completato ($mb MB)."
            return $true
        }
    } catch {
        Write-Log "Errore download ${Label}: $($_.Exception.Message)" "ERROR"
    }
    return $false
}

function Find-OpenFoamWindowsRoot {
    $cands = @(
        (Join-Path $env:USERPROFILE "OpenFOAM\v2412"),
        "C:\OpenFOAM\v2412"
    )
    foreach ($c in $cands) {
        $inter = Join-Path $c "msys64\home\ofuser\OpenFOAM\OpenFOAM-v2412\platforms\win64MingwDPInt32Opt\bin\interFoam.exe"
        if (Test-Path -LiteralPath $inter) { return $c }
    }
    return $null
}

try {
    Write-Log "=== KaioScale Setup Rapido OpenFOAM v2412 Nativo Windows + MS-MPI ==="
    Write-Log "Zero WSL2, zero Hyper-V, zero modifiche BIOS, zero riavvio Windows!"

    # 1. Check disk space (>= 3.5 GB needed for OpenFOAM v2412 MinGW)
    try {
        $drv = Get-PSDrive -Name ($env:SystemDrive.TrimEnd(':')) -ErrorAction SilentlyContinue
        if ($drv) {
            $freeGB = [math]::Round($drv.Free / 1GB, 1)
            Write-Log "Spazio libero su $($env:SystemDrive): $freeGB GB"
            if ($freeGB -lt 3.5) {
                Write-Log "ERRORE: Servono almeno 3.5 GB liberi su $($env:SystemDrive) (trovati $freeGB GB)." "ERROR"
                Pause-IfInteractive
                exit 1
            }
        }
    } catch {}

    # 2. Check / Install Official ESI OpenFOAM v2412 Windows MinGW (GPLv3 external)
    $ofRoot = Find-OpenFoamWindowsRoot
    if ($ofRoot) {
        Write-Log "OpenFOAM v2412 Nativo Windows già installato in: $ofRoot"
    } else {
        $ofInstaller = Join-Path $DownloadDir "OpenFOAM-v2412-windows-mingw.exe"
        $needDl = $true
        if ((Test-Path -LiteralPath $ofInstaller) -and (Get-Item -LiteralPath $ofInstaller).Length -gt 300MB) {
            Write-Log "Installer OpenFOAM v2412 già presente in cache locale."
            $needDl = $false
        }
        if ($needDl) {
            $ofUrl1 = "https://dl.openfoam.com/source/v2412/OpenFOAM-v2412-windows-mingw.exe"
            $ofUrl2 = "https://sourceforge.net/projects/openfoam/files/v2412/OpenFOAM-v2412-windows-mingw.exe/download"
            $ok = Download-FileReliable -Url $ofUrl1 -DestPath $ofInstaller -Label "ESI OpenFOAM v2412 Windows MinGW (~314 MB)" -MinBytes 250000000
            if (-not $ok) {
                Write-Log "Mirror primario non riuscito, provo SourceForge ufficiale ESI..." "WARN"
                $ok = Download-FileReliable -Url $ofUrl2 -DestPath $ofInstaller -Label "ESI OpenFOAM v2412 SourceForge (~314 MB)" -MinBytes 250000000
            }
            if (-not $ok) {
                Write-Log "ERRORE: Impossibile scaricare OpenFOAM v2412. Controlla connessione Internet / firewall." "ERROR"
                Pause-IfInteractive
                exit 2
            }
        }

        $targetOfDir = Join-Path $env:USERPROFILE "OpenFOAM\v2412"
        New-Item -ItemType Directory -Force -Path (Split-Path $targetOfDir -Parent) | Out-Null
        Write-Log "Installazione silenziosa OpenFOAM v2412 in $targetOfDir (attendere 1-3 minuti)..."
        # NSIS installer supports /S and /D=<dir> (last argument, unquoted!)
        $pOf = Start-Process -FilePath $ofInstaller -ArgumentList "/S /D=$targetOfDir" -Wait -PassThru
        Write-Log "Installer OpenFOAM ExitCode=$($pOf.ExitCode)"

        $ofRoot = Find-OpenFoamWindowsRoot
        if (-not $ofRoot) {
            Write-Log "Installazione silenziosa non ha popolato ${targetOfDir}: avvio installer interattivo ESI..." "WARN"
            $pOf2 = Start-Process -FilePath $ofInstaller -Wait -PassThru
            Write-Log "Installer interattivo ExitCode=$($pOf2.ExitCode)"
            $ofRoot = Find-OpenFoamWindowsRoot
        }
        if (-not $ofRoot) {
            Write-Log "ERRORE: OpenFOAM v2412 non rilevato dopo l'installazione. Verifica antivirus o installa in C:\OpenFOAM\v2412." "ERROR"
            Pause-IfInteractive
            exit 3
        }
        Write-Log "OpenFOAM v2412 verificato con successo in: $ofRoot"
    }

    # 3. Check / Install Official Microsoft MPI (for parallel multi-core CFD)
    $mpiExe = "C:\Program Files\Microsoft MPI\Bin\mpiexec.exe"
    if (Test-Path -LiteralPath $mpiExe) {
        Write-Log "Microsoft MPI già installato: $mpiExe"
    } else {
        Write-Log "Download Microsoft MPI ufficiale (~7 MB) per esecuzione parallela multi-core..."
        $mpiInst = Join-Path $DownloadDir "msmpisetup.exe"
        $mpiUrl = "https://github.com/microsoft/Microsoft-MPI/releases/download/v10.1.1/msmpisetup.exe"
        $okMpi = Download-FileReliable -Url $mpiUrl -DestPath $mpiInst -Label "Microsoft MPI v10.1.1" -MinBytes 2000000
        if ($okMpi) {
            Write-Log "Installazione Microsoft MPI (potrebbe richiedere conferma UAC)..."
            try {
                $pMpi = Start-Process -FilePath $mpiInst -ArgumentList "-unattend -full" -Verb RunAs -Wait -PassThru
                Write-Log "Microsoft MPI ExitCode=$($pMpi.ExitCode)"
            } catch {
                Write-Log "AVVISO: Installazione Microsoft MPI annullata ($($_.Exception.Message)). OpenFOAM funzionerà comunque in modalità 1 core." "WARN"
            }
        } else {
            Write-Log "AVVISO: Download MS-MPI non riuscito. OpenFOAM funzionerà comunque in modalità 1 core." "WARN"
        }
    }

    if (Test-Path -LiteralPath $mpiExe) {
        Write-Log "Ambiente CFD Nativo Windows + MS-MPI PRONTO AL 100%!"
    } else {
        Write-Log "Ambiente CFD Nativo Windows PRONTO (modalità 1 core; installa MS-MPI per multi-core)." "WARN"
    }

    # 4. Optional Self-Check
    if ($AppExe -and (Test-Path -LiteralPath $AppExe)) {
        Write-Log "Avvio self-check mini-CFD con $AppExe --self-check..."
        & "$AppExe" "--self-check" 2>&1 | ForEach-Object { Write-Log "[SelfCheck] $_" }
    }

    Write-Log "=== SETUP OPENFOAM v2412 COMPLETATO CON SUCCESSO ==="
    Pause-IfInteractive "OpenFOAM v2412 installato e pronto! Premi INVIO per chiudere"
    exit 0
} catch {
    Write-Log "ECCEZIONE SETUP: $($_.Exception.Message)" "ERROR"
    Pause-IfInteractive
    exit 99
}

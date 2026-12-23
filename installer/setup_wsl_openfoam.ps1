<#
.SYNOPSIS
    KaioScale Bulletproof Guided Environment Installer (WSL2 + Ubuntu 24.04 LTS + ESI OpenFOAM v2412 + OpenMPI).

    Key engineering guarantees:
      1. NEVER depends on Microsoft Store / Appx (downloads official Microsoft WSL2 .msi from GitHub
         and official Canonical Ubuntu 24.04 LTS WSL rootfs .tar.gz for `wsl --import`).
      2. Clean split elevation: ONLY Windows Optional Features (DISM) + WSL2 .msi run elevated via UAC (-Wait).
         Ubuntu import (`KaioScale-Ubuntu`) and OpenFOAM install run in the REAL logged-in user's account
         so HKCU WSL registration is ALWAYS visible to KaioScale.exe.
      3. Zero interactive UNIX username prompt (`KaioScale-Ubuntu` uses root cleanly with OpenMPI --allow-run-as-root).
      4. Uses $ErrorActionPreference="Continue" so native stderr from wsl.exe/dism.exe never kills the script silently.
      5. Streams every line to %LOCALAPPDATA%\KaioScale\logs\wsl_openfoam_setup.log (tailed live inside KaioScale UI).
#>
param(
    [switch]$InstallWslFeaturesOnly,
    [switch]$ResumeAfterReboot,
    [switch]$FromApp,
    [switch]$NonInteractive,
    [string]$AppExe = "",
    [string]$TargetLocalAppData = ""
)

$ErrorActionPreference = "Continue"
$ProgressPreference = "SilentlyContinue"
$env:WSL_UTF8 = "1"
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 -bor [Net.SecurityProtocolType]::Tls13
} catch {
    try { [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12 } catch {}
}

$BaseLocalAppData = if ($TargetLocalAppData) { $TargetLocalAppData } else { $env:LOCALAPPDATA }
$KaioDataDir = Join-Path $BaseLocalAppData "KaioScale"
$LogDir = Join-Path $KaioDataDir "logs"
$DownloadDir = Join-Path $KaioDataDir "setup_downloads"
$WslInstallDir = Join-Path $KaioDataDir "wsl_ubuntu"
New-Item -ItemType Directory -Force -Path $LogDir, $DownloadDir | Out-Null
$LogFile = Join-Path $LogDir "wsl_openfoam_setup.log"

if (-not $ResumeAfterReboot -and -not $InstallWslFeaturesOnly) {
    try { Set-Content -Path $LogFile -Value "" -Encoding UTF8 -ErrorAction SilentlyContinue } catch {}
}

function Write-Log {
    param([string]$Msg, [string]$Level = "INFO")
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$ts] [$Level] $Msg"
    Write-Host $line
    try { Add-Content -Path $LogFile -Value $line -Encoding UTF8 -ErrorAction SilentlyContinue } catch {}
}

function Pause-IfInteractive {
    param([string]$PromptText = "Premi INVIO per chiudere questa finestra")
    if (-not $NonInteractive -and -not $InstallWslFeaturesOnly) {
        try {
            Write-Host ""
            Read-Host $PromptText | Out-Null
        } catch {}
    }
}

function Test-IsAdmin {
    try {
        $id = [Security.Principal.WindowsIdentity]::GetCurrent()
        $p = New-Object Security.Principal.WindowsPrincipal($id)
        return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
    } catch { return $false }
}

function Download-FileReliable {
    param(
        [string]$Url,
        [string]$DestPath,
        [string]$Label = "file"
    )
    Write-Log "Download $Label da $Url ..."
    $curlExe = Get-Command curl.exe -ErrorAction SilentlyContinue
    if ($curlExe) {
        & $curlExe.Source -fL --retry 3 --retry-delay 3 --connect-timeout 20 -o "$DestPath" "$Url"
        if ($LASTEXITCODE -eq 0 -and (Test-Path -LiteralPath $DestPath) -and (Get-Item -LiteralPath $DestPath).Length -gt 1048576) {
            $mb = [math]::Round((Get-Item -LiteralPath $DestPath).Length / 1MB, 1)
            Write-Log "Download $Label completato ($mb MB)."
            return $true
        }
        Write-Log "curl.exe fallito (rc=$LASTEXITCODE), provo WebClient..." "WARN"
    }
    try {
        $wc = New-Object System.Net.WebClient
        $wc.Headers.Add("User-Agent", "KaioScale-Setup/1.0")
        $wc.DownloadFile($Url, $DestPath)
        if ((Test-Path -LiteralPath $DestPath) -and (Get-Item -LiteralPath $DestPath).Length -gt 1048576) {
            $mb = [math]::Round((Get-Item -LiteralPath $DestPath).Length / 1MB, 1)
            Write-Log "Download $Label completato ($mb MB)."
            return $true
        }
    } catch {
        Write-Log "Errore WebClient su ${Label}: $($_.Exception.Message)" "ERROR"
    }
    return $false
}

function Get-ModernWslExe {
    $candidates = @(
        (Join-Path $env:ProgramFiles "WSL\wsl.exe"),
        (Join-Path $env:SystemRoot "System32\wsl.exe")
    )
    foreach ($c in $candidates) {
        if (Test-Path -LiteralPath $c) { return $c }
    }
    $cmd = Get-Command wsl.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    return $null
}

function Test-ModernWslInstalled {
    $wsl = Get-ModernWslExe
    if (-not $wsl) { return $false }
    try {
        $vOut = (& $wsl --version 2>&1 | Out-String) -replace "`0", ""
        if ($LASTEXITCODE -eq 0 -and $vOut -match "WSL|Kernel|WSLg") {
            return $true
        }
        $stOut = (& $wsl --status 2>&1 | Out-String) -replace "`0", ""
        if ($LASTEXITCODE -eq 0 -and $stOut -notmatch "not installed|non .* installato|wsl\.exe --install") {
            return $true
        }
    } catch {}
    return $false
}

function Get-WslUbuntuDistro {
    $wsl = Get-ModernWslExe
    if (-not $wsl) { return $null }
    try {
        $raw = (& $wsl -l -q 2>$null | Out-String) -replace "`0", ""
        if ($LASTEXITCODE -ne 0) { return $null }
        $distros = @(
            $raw -split "`r?`n" |
            ForEach-Object { $_.Trim() } |
            Where-Object {
                $_ -and
                $_ -notmatch "^docker-desktop" -and
                $_ -notmatch "Windows Subsystem" -and
                $_ -notmatch "Sottosistema Windows"
            }
        )
        if ($distros.Count -eq 0) { return $null }
        $ks = $distros | Where-Object { $_ -ieq "KaioScale-Ubuntu" } | Select-Object -First 1
        if ($ks) { return $ks }
        $ubu = $distros | Where-Object { $_ -match "Ubuntu" } | Select-Object -First 1
        if ($ubu) { return $ubu }
        return ($distros | Select-Object -First 1)
    } catch { return $null }
}

function Convert-WinToWslPath {
    param([string]$WinPath)
    $norm = $WinPath -replace "\\", "/"
    if ($norm -match "^([A-Za-z]):/(.*)$") {
        $drv = $Matches[1].ToLower()
        return "/mnt/$drv/$($Matches[2])"
    }
    return $norm
}

function Test-DismFeatureEnabled {
    param([string]$FeatureName)
    try {
        $out = (& dism.exe /online /get-featureinfo /featurename:$FeatureName 2>&1 | Out-String)
        return ($out -match "State\s*:\s*Enabled|Stato\s*:\s*Abilitat")
    } catch { return $false }
}

# ==============================================================================
# ELEVATED SUB-PHASE: ONLY Windows Optional Features (DISM) + Microsoft WSL2 MSI
# ==============================================================================
if ($InstallWslFeaturesOnly) {
    try {
        Write-Log "[ADMIN] Verifica e attivazione componenti Windows WSL2 (DISM)..."
        $needReboot = $false

        $wslFeatOn = Test-DismFeatureEnabled "Microsoft-Windows-Subsystem-Linux"
        $vmpFeatOn = Test-DismFeatureEnabled "VirtualMachinePlatform"
        Write-Log "[ADMIN] Stato iniziale DISM: Subsystem-Linux=$wslFeatOn, VirtualMachinePlatform=$vmpFeatOn"

        if (-not $wslFeatOn) {
            Write-Log "[ADMIN] Abilitazione Microsoft-Windows-Subsystem-Linux..."
            & dism.exe /online /enable-feature /featurename:Microsoft-Windows-Subsystem-Linux /all /norestart | Out-Null
            $rc1 = $LASTEXITCODE
            Write-Log "[ADMIN] DISM WSL rc=$rc1"
            if ($rc1 -eq 3010) { $needReboot = $true }
        }
        if (-not $vmpFeatOn) {
            Write-Log "[ADMIN] Abilitazione VirtualMachinePlatform..."
            & dism.exe /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart | Out-Null
            $rc2 = $LASTEXITCODE
            Write-Log "[ADMIN] DISM VirtualMachinePlatform rc=$rc2"
            if ($rc2 -eq 3010) { $needReboot = $true }
        }

        # Install modern official Microsoft WSL2 MSI directly from GitHub (bypasses Microsoft Store!)
        if (-not (Test-ModernWslInstalled)) {
            Write-Log "[ADMIN] Ricerca ultima release ufficiale Microsoft WSL2 MSI su GitHub..."
            $msiUrl = "https://github.com/microsoft/WSL/releases/download/2.4.12/wsl.2.4.12.0.x64.msi"
            try {
                $rel = Invoke-RestMethod -Uri "https://api.github.com/repos/microsoft/WSL/releases/latest" -Headers @{ "User-Agent" = "KaioScale-Setup" } -TimeoutSec 20
                $asset = $rel.assets | Where-Object { $_.name -like "*.x64.msi" } | Select-Object -First 1
                if ($asset -and $asset.browser_download_url) {
                    $msiUrl = $asset.browser_download_url
                }
            } catch {
                Write-Log "[ADMIN] API GitHub WSL non raggiungibile, uso fallback MSI diretto ($msiUrl)." "WARN"
            }

            $msiPath = Join-Path $DownloadDir "wsl_latest_x64.msi"
            $dlOk = Download-FileReliable -Url $msiUrl -DestPath $msiPath -Label "Microsoft WSL2 MSI"
            if ($dlOk) {
                Write-Log "[ADMIN] Installazione silenziosa Microsoft WSL2 MSI (msiexec)..."
                $msiLog = Join-Path $LogDir "wsl_msi_install.log"
                $pMsi = Start-Process -FilePath "msiexec.exe" -ArgumentList "/i `"$msiPath`" /qn /norestart /L*v `"$msiLog`"" -Wait -PassThru
                Write-Log "[ADMIN] msiexec ExitCode=$($pMsi.ExitCode)"
                if ($pMsi.ExitCode -eq 3010) { $needReboot = $true }
                if ($pMsi.ExitCode -ne 0 -and $pMsi.ExitCode -ne 3010) {
                    Write-Log "[ADMIN] Avviso msiexec rc=$($pMsi.ExitCode) (dettagli in $msiLog), provo wsl --update..." "WARN"
                    $wslBin = Get-ModernWslExe
                    if ($wslBin) { & $wslBin --update 2>&1 | Out-Null }
                }
            } else {
                Write-Log "[ADMIN] Download MSI fallito, provo fallback wsl --install --no-distribution..." "WARN"
                $wslBin = Get-ModernWslExe
                if ($wslBin) { & $wslBin --install --no-distribution 2>&1 | Out-Null }
            }
        } else {
            Write-Log "[ADMIN] Runtime WSL2 moderno già installato."
        }

        if ($needReboot) {
            Write-Log "[ADMIN] Componenti Windows attivati: richiesto un riavvio di Windows (rc=3010)." "WARN"
            exit 3010
        }
        Write-Log "[ADMIN] Fase amministrativa WSL2 completata con successo."
        exit 0
    } catch {
        Write-Log "[ADMIN] ECCEZIONE: $($_.Exception.Message)" "ERROR"
        exit 11
    }
}

# ==============================================================================
# MAIN USER-CONTEXT FLOW (HKCU WSL Distro + Ubuntu 24.04 RootFS + OpenFOAM v2412)
# ==============================================================================
try {
    Write-Log "=== KaioScale Setup Guidato WSL2 + Ubuntu 24.04 + OpenFOAM v2412 ==="
    Write-Log "Utente Windows: $env:USERNAME | Cartella dati: $KaioDataDir"

    # 1. Pre-flight Hardware Checks
    try {
        $cs = Get-CimInstance Win32_ComputerSystem -ErrorAction SilentlyContinue
        if ($cs) {
            $ramGB = [math]::Round($cs.TotalPhysicalMemory / 1GB, 1)
            Write-Log "RAM Sistema: $ramGB GB"
            if ($ramGB -lt 7.5) {
                Write-Log "ATTENZIONE: RAM rilevata $ramGB GB (< 8 GB consigliati per snappyHexMesh 200k celle)." "WARN"
            }
        }
    } catch {}

    try {
        $sysDrive = (Split-Path -Qualifier $KaioDataDir).TrimEnd(':')
        $drv = Get-PSDrive -Name $sysDrive -ErrorAction SilentlyContinue
        if ($drv) {
            $freeGB = [math]::Round($drv.Free / 1GB, 1)
            Write-Log "Spazio libero su ${sysDrive}: $freeGB GB"
            if ($freeGB -lt 10.0) {
                Write-Log "ERRORE: Servono almeno 10 GB liberi su ${sysDrive}: per Ubuntu + OpenFOAM v2412 (trovati $freeGB GB)." "ERROR"
                Pause-IfInteractive
                exit 1
            }
        }
    } catch {}

    # 2. Check if WSL2 runtime is ready; if not, elevate ONLY the DISM + WSL2 MSI sub-phase!
    $wslReady = Test-ModernWslInstalled
    $existingDistro = Get-WslUbuntuDistro

    if (-not $wslReady -and -not $existingDistro) {
        Write-Log "Runtime WSL2 non ancora configurato. Avvio attivazione componenti Windows + WSL2 MSI (richiede conferma UAC)..."
        $elevArgs = "-NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -InstallWslFeaturesOnly -TargetLocalAppData `"$BaseLocalAppData`""
        if (Test-IsAdmin) {
            $pAdmin = Start-Process -FilePath "powershell.exe" -ArgumentList $elevArgs -Wait -PassThru -NoNewWindow
            $adminRc = $pAdmin.ExitCode
        } else {
            try {
                $pAdmin = Start-Process -FilePath "powershell.exe" -Verb RunAs -ArgumentList $elevArgs -Wait -PassThru
                $adminRc = $pAdmin.ExitCode
            } catch {
                Write-Log "ERRORE: Conferma Amministratore (UAC) annullata o negata ($($_.Exception.Message))." "ERROR"
                Pause-IfInteractive
                exit 2
            }
        }

        if ($adminRc -eq 3010 -and -not $ResumeAfterReboot) {
            $runOncePath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce"
            $resumeCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -ResumeAfterReboot"
            if ($AppExe) { $resumeCmd += " -AppExe `"$AppExe`"" }
            try { New-ItemProperty -Path $runOncePath -Name "KaioScale_ResumeSetup" -Value $resumeCmd -PropertyType String -Force | Out-Null } catch {}

            Write-Log "WSL2 attivato! E' necessario RIAVVIARE Windows una sola volta." "WARN"
            Write-Log "Dopo il riavvio l'installazione di Ubuntu 24.04 + OpenFOAM v2412 riprenderà automaticamente."
            if (-not $NonInteractive) {
                $ans = Read-Host "Vuoi riavviare Windows adesso per completare il setup? (S/N)"
                if ($ans -match "^[sSyY]") {
                    Restart-Computer -Force
                    exit 0
                }
            }
            Pause-IfInteractive "Riavvia Windows appena possibile, poi l'installazione completerà automaticamente. Premi INVIO"
            exit 3010
        } elseif ($adminRc -ne 0 -and $adminRc -ne 3010) {
            Write-Log "ERRORE durante la fase amministrativa WSL2 (rc=$adminRc). Controlla $LogFile." "ERROR"
            Pause-IfInteractive
            exit $adminRc
        }
    }

    $wslBin = Get-ModernWslExe
    if (-not $wslBin) {
        Write-Log "ERRORE: wsl.exe non trovato anche dopo il setup WSL2. Riavvia Windows e riprova." "ERROR"
        Pause-IfInteractive
        exit 3
    }
    Write-Log "Eseguibile WSL2 rilevato: $wslBin"
    & $wslBin --set-default-version 2 2>$null | Out-Null

    # 3. Ensure Ubuntu distribution exists in THIS user's HKCU (zero Microsoft Store dependency!)
    $targetDistro = Get-WslUbuntuDistro
    if (-not $targetDistro) {
        Write-Log "Nessuna distribuzione Ubuntu WSL2 trovata: installazione diretta Ubuntu 24.04 LTS (senza Microsoft Store)..."
        $rootfsUrl = "https://cloud-images.ubuntu.com/wsl/releases/24.04/current/ubuntu-noble-wsl-amd64-24.04lts.rootfs.tar.gz"
        $rootfsTar = Join-Path $DownloadDir "ubuntu-24.04-wsl-amd64.rootfs.tar.gz"

        $needDownload = $true
        if ((Test-Path -LiteralPath $rootfsTar) -and (Get-Item -LiteralPath $rootfsTar).Length -gt 200MB) {
            Write-Log "Trovato archivio Ubuntu 24.04 rootfs già scaricato in cache: $rootfsTar"
            $needDownload = $false
        }
        if ($needDownload) {
            $dlRoot = Download-FileReliable -Url $rootfsUrl -DestPath $rootfsTar -Label "Ubuntu 24.04 LTS WSL RootFS (~340 MB)"
            if (-not $dlRoot) {
                Write-Log "ERRORE: Impossibile scaricare Ubuntu 24.04 LTS da Canonical ($rootfsUrl). Controlla connessione Internet / firewall." "ERROR"
                Pause-IfInteractive
                exit 4
            }
        }

        New-Item -ItemType Directory -Force -Path $WslInstallDir | Out-Null
        Write-Log "Importazione distribuzione 'KaioScale-Ubuntu' in $WslInstallDir (WSL2)..."
        $impOut = (& $wslBin --import "KaioScale-Ubuntu" "$WslInstallDir" "$rootfsTar" --version 2 2>&1 | Out-String) -replace "`0", ""
        $impRc = $LASTEXITCODE
        Write-Log "wsl --import ExitCode=$impRc $($impOut.Trim())"
        if ($impRc -ne 0) {
            if ($impOut -match "0x80370102|HCS_E_HYPERV|virtual") {
                Write-Log "ERRORE VIRTUALIZZAZIONE BIOS (0x80370102): Abilita 'Intel VT-x' o 'AMD SVM Mode' nel BIOS/UEFI del PC!" "ERROR"
                Pause-IfInteractive
                exit 5
            }
            if ($impOut -match "0x8007019e|0x80370114|reboot|riavvi") {
                Write-Log "E' necessario RIAVVIARE Windows prima di importare la VM WSL2." "WARN"
                $runOncePath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\RunOnce"
                $resumeCmd = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$PSCommandPath`" -ResumeAfterReboot"
                if ($AppExe) { $resumeCmd += " -AppExe `"$AppExe`"" }
                try { New-ItemProperty -Path $runOncePath -Name "KaioScale_ResumeSetup" -Value $resumeCmd -PropertyType String -Force | Out-Null } catch {}
                Pause-IfInteractive "Riavvia Windows: al riavvio l'installazione di Ubuntu + OpenFOAM partirà da sola. Premi INVIO"
                exit 3010
            }
            Write-Log "ERRORE importazione Ubuntu WSL2 (rc=$impRc): $($impOut.Trim())" "ERROR"
            Pause-IfInteractive
            exit 6
        }
        $targetDistro = "KaioScale-Ubuntu"
    }
    Write-Log "Distribuzione Ubuntu attiva selezionata: $targetDistro"

    # 4. Smoke-test Linux shell inside $targetDistro (as root, non-interactive!)
    $probeOut = (& $wslBin -d $targetDistro -u root -- echo "WSL_LINUX_OK" 2>&1 | Out-String) -replace "`0", ""
    if ($LASTEXITCODE -ne 0 -or $probeOut -notmatch "WSL_LINUX_OK") {
        Write-Log "ERRORE avvio shell Linux dentro '$targetDistro' (rc=$LASTEXITCODE): $($probeOut.Trim())" "ERROR"
        if ($probeOut -match "0x80370102|HCS_E_HYPERV|Virtual Machine Platform") {
            Write-Log "Azione richiesta: abilita Virtualizzazione Hardware (Intel VT-x / AMD SVM) nel BIOS e riavvia Windows." "ERROR"
        } elseif ($probeOut -match "0x8007019e|reboot|riavvi") {
            Write-Log "Azione richiesta: riavvia Windows una volta per completare l'attivazione WSL2." "WARN"
        }
        Pause-IfInteractive
        exit 7
    }
    Write-Log "Shell Linux '$targetDistro' verificata e funzionante!"

    # 5. Check / Install ESI OpenFOAM v2412 + OpenMPI inside $targetDistro
    $preCmd = 'for p in /usr/lib/openfoam/openfoam2412/etc/bashrc /opt/openfoam2412/etc/bashrc; do [ -f "$p" ] && source "$p" && break; done; command -v interFoam && command -v mpirun'
    $preOut = (& $wslBin -d $targetDistro -u root -- bash -lc $preCmd 2>&1 | Out-String)
    if ($LASTEXITCODE -eq 0 -and $preOut -match "interFoam" -and $preOut -match "mpirun") {
        Write-Log "OpenFOAM v2412 + OpenMPI risultano già installati e operativi in '$targetDistro'!"
    } else {
        Write-Log "Installazione OpenFOAM v2412 + OpenMPI dentro '$targetDistro' (può richiedere 3-8 minuti)..."
        $bashSetup = @'
set -e
export DEBIAN_FRONTEND=noninteractive
export OMPI_ALLOW_RUN_AS_ROOT=1
export OMPI_ALLOW_RUN_AS_ROOT_CONFIRM=1

echo "[Ubuntu] Controllo DNS verso dl.openfoam.com..."
if ! getent hosts dl.openfoam.com >/dev/null 2>&1; then
    echo "[Ubuntu] DNS WSL auto-resolv non risponde, applico fallback temporaneo 8.8.8.8 / 1.1.1.1..."
    rm -f /etc/resolv.conf 2>/dev/null || true
    printf "nameserver 8.8.8.8\nnameserver 1.1.1.1\n" > /etc/resolv.conf
fi
if ! getent hosts dl.openfoam.com >/dev/null 2>&1; then
    echo "ERRORE DNS/RETE: Ubuntu WSL2 non riesce a raggiungere dl.openfoam.com. Verifica VPN/Firewall Windows."
    exit 12
fi

echo "[Ubuntu] Aggiornamento pacchetti base (curl, ca-certificates, gnupg, openmpi-bin)..."
apt-get update -y
apt-get install -y curl ca-certificates gnupg openmpi-bin

if [ ! -d /usr/lib/openfoam/openfoam2412 ] && [ ! -d /opt/openfoam2412 ]; then
    echo "[Ubuntu] Aggiunta repository ufficiale ESI OpenFOAM (dl.openfoam.com)..."
    curl -fsSL https://dl.openfoam.com/add-debian-repo.sh | bash
    apt-get update -y
    echo "[Ubuntu] Download e installazione openfoam2412-default (~400 MB)..."
    apt-get install -y openfoam2412-default
fi

OF_BASHRC=""
for p in /usr/lib/openfoam/openfoam2412/etc/bashrc /opt/openfoam2412/etc/bashrc; do
    if [ -f "$p" ]; then
        OF_BASHRC="$p"
        break
    fi
done
if [ -z "$OF_BASHRC" ]; then
    echo "ERRORE: OpenFOAM v2412 bashrc non trovato dopo apt-get install!"
    exit 14
fi

source "$OF_BASHRC"
if ! grep -q "openfoam2412/etc/bashrc" /root/.bashrc 2>/dev/null; then
    echo "source $OF_BASHRC" >> /root/.bashrc
fi

echo "[Ubuntu] Verifica binari CFD:"
which interFoam
which snappyHexMesh
which blockMesh
which createBaffles
which decomposePar
which mpirun
mpirun --allow-run-as-root --version | head -n 1
echo "OPENFOAM_V2412_READY"
'@
        $tmpBash = Join-Path $LogDir "install_openfoam_v2412.sh"
        [System.IO.File]::WriteAllText($tmpBash, ($bashSetup -replace "`r`n", "`n"), (New-Object System.Text.UTF8Encoding($false)))
        $wslBashPath = Convert-WinToWslPath -WinPath $tmpBash
        Write-Log "Esecuzione script installazione OpenFOAM dentro '$targetDistro' ($wslBashPath)..."

        & $wslBin -d $targetDistro -u root -- bash "$wslBashPath" 2>&1 | ForEach-Object {
            $ln = $_.ToString()
            Write-Log "[Ubuntu] $ln"
        }
        $ofRc = $LASTEXITCODE
        if ($ofRc -ne 0) {
            Write-Log "ERRORE installazione OpenFOAM v2412 in '$targetDistro' (rc=$ofRc). Controlla connessione/log: $LogFile" "ERROR"
            Pause-IfInteractive
            exit 8
        }
    }

    Write-Log "OpenFOAM v2412 + OpenMPI verificati e pronti dentro '$targetDistro'!"

    # 6. Optional Self-Check with KaioScale.exe
    if ($AppExe -and (Test-Path -LiteralPath $AppExe)) {
        Write-Log "Avvio self-check finale con $AppExe --self-check ..."
        & "$AppExe" "--self-check" 2>&1 | ForEach-Object { Write-Log "[SelfCheck] $_" }
    }

    Write-Log "=== SETUP AMBIENTE CFD COMPLETATO CON SUCCESSO ==="
    Pause-IfInteractive "Installazione WSL2 + Ubuntu 24.04 + OpenFOAM v2412 completata! Premi INVIO per chiudere"
    exit 0
} catch {
    Write-Log "ECCEZIONE SETUP: $($_.Exception.Message)" "ERROR"
    Pause-IfInteractive
    exit 99
}

[CmdletBinding()]
param(
    [string] $Version = "latest",
    [string] $Repo = "iifaneo/LoomCast",
    [string] $InstallDir = (Join-Path $env:LOCALAPPDATA "LoomCast\app"),
    [string] $LocalZip = "",
    [switch] $NoShortcut,
    [switch] $NoPath
)

$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

function Fail([string] $Message) {
    Write-Host "[LoomCast] ERROR: $Message" -ForegroundColor Red
    exit 1
}

function Step([string] $Message) {
    Write-Host "[LoomCast] $Message" -ForegroundColor Cyan
}

# 1. Verify Windows x64
if (-not [Environment]::Is64BitOperatingSystem) {
    Fail "LoomCast Windows all-in-one package requires 64-bit Windows (x64)."
}

# Enable TLS 1.2 for PowerShell 5.1 downloads from GitHub
try {
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
} catch {}

try {
    [Console]::OutputEncoding = [System.Text.Encoding]::UTF8
} catch {}

$InstallDir = [System.IO.Path]::GetFullPath($InstallDir)
$ParentDir = Split-Path -Parent $InstallDir

# 2. Refuse to overwrite running binaries inside InstallDir
$TargetNames = @("LoomCast.exe", "LoomCastEditor.exe", "loomcast-cli.exe")
if (Test-Path -LiteralPath $InstallDir) {
    $Prefix = $InstallDir.TrimEnd('\') + '\'
    $Running = @()
    try {
        $Procs = Get-CimInstance Win32_Process -Filter "Name='LoomCast.exe' OR Name='LoomCastEditor.exe' OR Name='loomcast-cli.exe'" -ErrorAction SilentlyContinue
        foreach ($p in $Procs) {
            if ($p.ExecutablePath -and $p.ExecutablePath.StartsWith($Prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
                $Running += "$($p.Name) (PID $($p.ProcessId))"
            }
        }
    } catch {
        # Fallback if CIM is restricted
        foreach ($procName in @("LoomCast", "LoomCastEditor", "loomcast-cli")) {
            $ps = Get-Process -Name $procName -ErrorAction SilentlyContinue
            foreach ($p in $ps) {
                try {
                    if ($p.Path -and $p.Path.StartsWith($Prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
                        $Running += "$($p.ProcessName).exe (PID $($p.Id))"
                    }
                } catch {}
            }
        }
    }
    if ($Running.Count -gt 0) {
        Fail ("Please close running LoomCast process(es) in '$InstallDir' before installing/upgrading: " + ($Running -join ", "))
    }
}

# 3. Prepare temp workspace on the same parent drive for atomic rename
if (-not (Test-Path -LiteralPath $ParentDir)) {
    New-Item -ItemType Directory -Path $ParentDir -Force | Out-Null
}
$StageRoot = Join-Path $ParentDir (".loomcast-install-" + [Guid]::NewGuid().ToString("N"))
New-Item -ItemType Directory -Path $StageRoot -Force | Out-Null
$BackupDir = ""

try {
    $ZipPath = ""
    $ExpectedHash = ""

    if ($LocalZip) {
        $ZipPath = (Resolve-Path -LiteralPath $LocalZip).Path
        Step "Using local archive: $ZipPath"
        $ShaFile = $ZipPath + ".sha256"
        if (Test-Path -LiteralPath $ShaFile) {
            $ShaText = (Get-Content -LiteralPath $ShaFile -Raw).Trim()
            if ($ShaText -match '^([0-9a-fA-F]{64})\b') {
                $ExpectedHash = $Matches[1].ToLowerInvariant()
            } else {
                Fail "Invalid SHA-256 file format: $ShaFile"
            }
        } else {
            Write-Host "[LoomCast] NOTE: No sibling .sha256 file found; skipping checksum verification." -ForegroundColor Yellow
        }
    } else {
        $Headers = @{ "User-Agent" = "LoomCast-Installer" }
        if ($Version -eq "latest") {
            $ApiUrl = "https://api.github.com/repos/$Repo/releases/latest"
            Step "Querying latest release from GitHub ($Repo)..."
        } else {
            $Tag = $Version
            if ($Tag -notmatch '^v') { $Tag = "v$Tag" }
            $ApiUrl = "https://api.github.com/repos/$Repo/releases/tags/$Tag"
            Step "Querying release $Tag from GitHub ($Repo)..."
        }

        $Release = Invoke-RestMethod -Uri $ApiUrl -Headers $Headers -UseBasicParsing
        $ZipAsset = $Release.assets | Where-Object { $_.name -match '^LoomCast-.*-win-x64\.zip$' } | Select-Object -First 1
        if (-not $ZipAsset) {
            Fail "Could not find LoomCast-*-win-x64.zip asset in release $($Release.tag_name)."
        }
        $ShaAsset = $Release.assets | Where-Object { $_.name -eq ($ZipAsset.name + ".sha256") } | Select-Object -First 1

        $ZipPath = Join-Path $StageRoot $ZipAsset.name
        Step "Downloading $($ZipAsset.name)..."
        Invoke-WebRequest -Uri $ZipAsset.browser_download_url -OutFile $ZipPath -Headers $Headers -UseBasicParsing

        if ($ShaAsset) {
            $ShaPath = Join-Path $StageRoot $ShaAsset.name
            Invoke-WebRequest -Uri $ShaAsset.browser_download_url -OutFile $ShaPath -Headers $Headers -UseBasicParsing
            $ShaText = (Get-Content -LiteralPath $ShaPath -Raw).Trim()
            if ($ShaText -match '^([0-9a-fA-F]{64})\b') {
                $ExpectedHash = $Matches[1].ToLowerInvariant()
            } else {
                Fail "Invalid SHA-256 content in $($ShaAsset.name)."
            }
        } else {
            Write-Host "[LoomCast] NOTE: Release does not provide $($ZipAsset.name).sha256; skipping checksum verification." -ForegroundColor Yellow
        }
    }

    if ($ExpectedHash) {
        Step "Verifying SHA-256 checksum..."
        $ActualHash = (Get-FileHash -LiteralPath $ZipPath -Algorithm SHA256).Hash.ToLowerInvariant()
        if ($ActualHash -ne $ExpectedHash) {
            Fail "SHA-256 mismatch! Expected $ExpectedHash, got $ActualHash."
        }
    }

    # 4. Extract and validate bundle contents
    $ExtractDir = Join-Path $StageRoot "extract"
    New-Item -ItemType Directory -Path $ExtractDir -Force | Out-Null
    Step "Extracting package..."
    Expand-Archive -LiteralPath $ZipPath -DestinationPath $ExtractDir -Force

    $PayloadDir = $ExtractDir
    $TopEntries = @(Get-ChildItem -LiteralPath $ExtractDir)
    if ($TopEntries.Count -eq 1 -and $TopEntries[0].PSIsContainer) {
        $PayloadDir = $TopEntries[0].FullName
    }

    foreach ($Required in @("LoomCast.exe", "LoomCastEditor.exe", "loomcast-cli.exe", "geometry\index.json")) {
        $CheckPath = Join-Path $PayloadDir $Required
        if (-not (Test-Path -LiteralPath $CheckPath)) {
            Fail "Incomplete LoomCast bundle: missing $Required"
        }
    }

    # 5. Swap into InstallDir (never touch workspace folder)
    Step "Installing to $InstallDir ..."
    $StagedApp = Join-Path $StageRoot "app_ready"
    Move-Item -LiteralPath $PayloadDir -Destination $StagedApp

    if (Test-Path -LiteralPath $InstallDir) {
        $BackupDir = Join-Path $ParentDir (".loomcast-backup-" + [Guid]::NewGuid().ToString("N"))
        Move-Item -LiteralPath $InstallDir -Destination $BackupDir
    }

    try {
        Move-Item -LiteralPath $StagedApp -Destination $InstallDir
    } catch {
        if ($BackupDir -and (Test-Path -LiteralPath $BackupDir) -and -not (Test-Path -LiteralPath $InstallDir)) {
            Move-Item -LiteralPath $BackupDir -Destination $InstallDir
        }
        throw
    }

    if ($BackupDir -and (Test-Path -LiteralPath $BackupDir)) {
        Remove-Item -LiteralPath $BackupDir -Recurse -Force -ErrorAction SilentlyContinue
        $BackupDir = ""
    }

    # 6. Add InstallDir to User PATH idempotently
    if (-not $NoPath) {
        $UserPath = [Environment]::GetEnvironmentVariable("Path", "User")
        $Entries = @()
        if ($UserPath) {
            $Entries = $UserPath.Split(';') | Where-Object { $_ -and $_.Trim() -ne "" }
        }
        $AlreadyPresent = $false
        foreach ($e in $Entries) {
            if ($e.TrimEnd('\').Equals($InstallDir.TrimEnd('\'), [System.StringComparison]::OrdinalIgnoreCase)) {
                $AlreadyPresent = $true
                break
            }
        }
        if (-not $AlreadyPresent) {
            $NewUserPath = (@($Entries) + @($InstallDir)) -join ';'
            [Environment]::SetEnvironmentVariable("Path", $NewUserPath, "User")
            Step "Added $InstallDir to User PATH."
        }
        $SessionEntries = $env:PATH.Split(';') | Where-Object { $_ -and $_.Trim() -ne "" }
        $InSession = $false
        foreach ($e in $SessionEntries) {
            if ($e.TrimEnd('\').Equals($InstallDir.TrimEnd('\'), [System.StringComparison]::OrdinalIgnoreCase)) {
                $InSession = $true
                break
            }
        }
        if (-not $InSession) {
            $env:PATH = "$InstallDir;$env:PATH"
        }
    }

    # 7. Create Start Menu and Desktop shortcuts
    if (-not $NoShortcut) {
        try {
            $Wsh = New-Object -ComObject WScript.Shell
            $ExePath = Join-Path $InstallDir "LoomCast.exe"
            $StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs"
            $DesktopDir = [Environment]::GetFolderPath("Desktop")
            foreach ($Dir in @($StartMenuDir, $DesktopDir)) {
                if ($Dir -and (Test-Path -LiteralPath $Dir)) {
                    $Lnk = $Wsh.CreateShortcut((Join-Path $Dir "LoomCast.lnk"))
                    $Lnk.TargetPath = $ExePath
                    $Lnk.WorkingDirectory = $InstallDir
                    $Lnk.IconLocation = "$ExePath,0"
                    $Lnk.Description = "LoomCast 3D Construction Guides"
                    $Lnk.Save()
                }
            }
            Step "Created Start Menu and Desktop shortcuts."
        } catch {
            Write-Host "[LoomCast] NOTE: Failed to create shortcuts: $_" -ForegroundColor Yellow
        }
    }

    # 8. Verify installation and print standard MCP JSON config
    $CliExe = Join-Path $InstallDir "loomcast-cli.exe"
    Step "Running self-check (loomcast-cli.exe doctor)..."
    $DoctorJson = & $CliExe doctor
    if ($LASTEXITCODE -ne 0) {
        Fail "loomcast-cli.exe doctor failed with exit code $LASTEXITCODE."
    }

    $Doctor = $DoctorJson | ConvertFrom-Json
    if (-not $Doctor.ok) {
        Fail "Self-check reported not ready: $DoctorJson"
    }

    Write-Host ""
    Write-Host "=== LoomCast $($Doctor.version) installed successfully ===" -ForegroundColor Green
    Write-Host "App directory : $InstallDir"
    Write-Host "Desktop app   : $(Join-Path $InstallDir 'LoomCast.exe')"
    Write-Host "CLI & MCP     : $CliExe"
    Write-Host "Workspace     : $($Doctor.workspace)"
    Write-Host ""
    Write-Host "MCP configuration JSON (register in your AI Agent / IDE):" -ForegroundColor Cyan
    Write-Host ($Doctor.mcp_config | ConvertTo-Json -Depth 10)
} finally {
    if (Test-Path -LiteralPath $StageRoot) {
        Remove-Item -LiteralPath $StageRoot -Recurse -Force -ErrorAction SilentlyContinue
    }
}

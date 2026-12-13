<#
kompas-mcp installer for Windows (no admin rights needed).

  powershell -ExecutionPolicy Bypass -c "irm https://github.com/biryak/kompas-otk/releases/latest/download/install.ps1 | iex"

What it does:
  1. checks Windows x64 and KOMPAS-3D (COM registration);
  2. installs uv (https://docs.astral.sh/uv/) for the current user if it is missing;
  3. downloads the kompas-mcp wheel of the chosen release from GitHub and verifies its SHA256 against
     SHA256SUMS.txt of the same release (the package is not code-signed);
  4. installs it with `uv tool install` (own isolated Python, nothing system-wide) and puts it on PATH;
  5. runs `kompas-mcp doctor`;
  6. registers the server in the MCP clients found on this computer, asking for each one
     (`kompas-mcp connect`: Claude Desktop/Code, VS Code Copilot, Cursor, Windsurf, Gemini CLI, Codex CLI,
     LM Studio; a backup of every config is kept). Any other client: `kompas-mcp connect --print`.

Options:  & ([scriptblock]::Create((irm <the URL above>))) [-Version v1.1.0] [-Roots "D:\CAD;E:\Projects"]
          [-Clients "cursor,vscode"] [-Yes] [-Uninstall]
          (or save the file and run .\install.ps1 with the same options)
  -Clients  only these clients (ids from `kompas-mcp connect`), without asking; "none" - no client
  -Yes      no questions: every client found, Documents as the folder unless -Roots is given
  -Wheel    install a kompas_mcp-*.whl you already have (offline); its SHA256 is then yours to check
Messages are in English on purpose: Windows PowerShell 5.1 may garble non-ASCII text in `irm | iex`.
#>
param(
    [string]$Version = "latest",
    [string]$Repo = "biryak/kompas-otk",
    [string]$Roots = "",
    [string]$Clients = "",
    [string]$Wheel = "",
    [switch]$Yes,
    [switch]$Uninstall
)
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

function Say($m) { Write-Host "[kompas-mcp] $m" }
function Ask($q) {
    if ($Yes) { return $true }
    $a = Read-Host "$q [Y/n]"
    return ($a -eq "" -or $a -match '^[yY]' -or $a -match ('^[' + [char]0x434 + [char]0x414 + ']'))
}
$Self = "& ([scriptblock]::Create((irm https://github.com/$Repo/releases/latest/download/install.ps1)))"

# Claude Desktop config of installs made by 0.5.0 (its kompas-mcp has no `disconnect`): classic %APPDATA%\Claude,
# Windows-package builds %LOCALAPPDATA%\Claude-Data\<package> or the package's LocalCache.
function Remove-Legacy {
    $dirs = @()
    $dirs += Get-ChildItem (Join-Path $env:LOCALAPPDATA "Claude-Data") -Directory -ErrorAction SilentlyContinue |
        ForEach-Object { $_.FullName }
    $dirs += Get-ChildItem (Join-Path $env:LOCALAPPDATA "Packages") -Directory -Filter "Claude_*" -ErrorAction SilentlyContinue |
        ForEach-Object { Join-Path $_.FullName "LocalCache\Roaming\Claude" }
    $dirs += Join-Path $env:APPDATA "Claude"
    foreach ($d in $dirs) {
        $cfg = Join-Path $d "claude_desktop_config.json"
        if (-not (Test-Path $cfg)) { continue }
        $j = Get-Content $cfg -Raw -Encoding UTF8 | ConvertFrom-Json
        if ($j.mcpServers -and $j.mcpServers.PSObject.Properties["kompas"]) {
            # keep the FIRST backup (the config as it was before kompas-mcp), like clients.py
            if (-not (Test-Path "$cfg.bak-kompas-mcp")) { Copy-Item $cfg "$cfg.bak-kompas-mcp" }
            $j.mcpServers.PSObject.Properties.Remove("kompas")
            [IO.File]::WriteAllText($cfg, ($j | ConvertTo-Json -Depth 20), (New-Object Text.UTF8Encoding($false)))
            if ($dropBak) { Remove-Item "$cfg.bak-kompas-mcp" -Force; Say "removed from Claude Desktop config" }
            else { Say "removed from Claude Desktop config (backup: $cfg.bak-kompas-mcp)" }
        }
    }
    if (Get-Command claude -ErrorAction SilentlyContinue) { claude mcp remove kompas -s user 2>$null }
}


# ------------------------------------------------------------------ uninstall
if ($Uninstall) {
    $old = Get-Command kompas-mcp -ErrorAction SilentlyContinue
    if (Get-Command uv -ErrorAction SilentlyContinue) {
        $b = Join-Path (uv tool dir --bin).Trim() "kompas-mcp.exe"
        if (Test-Path $b) { $old = $b }
    }
    $done = $false
    # backups of client configs may hold other servers' API keys (security audit 0.6.0)
    $dropBak = Ask "Also delete the backups of AI-client configs made by kompas-mcp (*.bak-kompas-mcp)?"
    if ($old) {
        if ($dropBak) { & $old disconnect --all --remove-backups } else { & $old disconnect --all }
        $done = ($LASTEXITCODE -eq 0)
    }
    if (-not $done) { Remove-Legacy }
    if (Get-Command uv -ErrorAction SilentlyContinue) { uv tool uninstall kompas-mcp }
    $data = Join-Path $env:LOCALAPPDATA "kompas-mcp"
    if ((Test-Path $data) -and (Ask "Delete logs, backups and caches in $data ?")) { Remove-Item $data -Recurse -Force }
    Say "uninstalled"
    return
}

# ------------------------------------------------------------------ checks
if (-not [Environment]::Is64BitOperatingSystem) { throw "64-bit Windows is required" }
$isAdmin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole(
    [Security.Principal.WindowsBuiltInRole]::Administrator)
if ($isAdmin) { Say "WARNING: running elevated. Install and use kompas-mcp as a normal user (same as KOMPAS)." }
$prog = Get-ItemProperty "Registry::HKEY_CLASSES_ROOT\KOMPAS.Application.7\CLSID" -ErrorAction SilentlyContinue
if (-not $prog) { Say "WARNING: KOMPAS-3D (KOMPAS.Application.7) is not registered on this computer." }

# ------------------------------------------------------------------ uv
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    if (-not (Ask "uv (Python package manager by Astral) is required. Install it for the current user?")) { throw "uv is required" }
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
    $env:Path = "$env:USERPROFILE\.local\bin;$env:Path"
    if (-not (Get-Command uv -ErrorAction SilentlyContinue)) { throw "uv was installed but is not on PATH; open a new terminal and rerun" }
}

# ------------------------------------------------------------------ release assets
if ($Wheel) {
    if (-not (Test-Path $Wheel)) { throw "wheel not found: $Wheel" }
    $tmp = Join-Path $env:TEMP ("kompas-mcp-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
    New-Item -ItemType Directory $tmp | Out-Null
    $whlPath = Join-Path $tmp (Split-Path $Wheel -Leaf)
    Copy-Item $Wheel $whlPath
    $rel = [pscustomobject]@{ tag_name = "local" }
    Say "local wheel $(Split-Path $Wheel -Leaf): SHA256 is not checked (compare it with SHA256SUMS.txt yourself)"
} else {
$api = if ($Version -eq "latest") { "https://api.github.com/repos/$Repo/releases/latest" } else { "https://api.github.com/repos/$Repo/releases/tags/$Version" }
$rel = Invoke-RestMethod $api -Headers @{ "User-Agent" = "kompas-mcp-installer" }
$wheel = $rel.assets | Where-Object { $_.name -like "kompas_mcp-*.whl" } | Select-Object -First 1
$sums = $rel.assets | Where-Object { $_.name -eq "SHA256SUMS.txt" } | Select-Object -First 1
if (-not $wheel -or -not $sums) { throw "release $($rel.tag_name) has no wheel or SHA256SUMS.txt" }
$tmp = Join-Path $env:TEMP ("kompas-mcp-" + [guid]::NewGuid().ToString("N").Substring(0, 8))
New-Item -ItemType Directory $tmp | Out-Null
$whlPath = Join-Path $tmp $wheel.name
Invoke-WebRequest $wheel.browser_download_url -OutFile $whlPath -UseBasicParsing
$sumText = (Invoke-WebRequest $sums.browser_download_url -UseBasicParsing).Content
if ($sumText -is [byte[]]) { $sumText = [Text.Encoding]::ASCII.GetString($sumText) }
$expected = ($sumText -split "`n" | Where-Object { $_ -match [regex]::Escape($wheel.name) } | Select-Object -First 1) -split '\s+' | Select-Object -First 1
$actual = (Get-FileHash $whlPath -Algorithm SHA256).Hash.ToLower()
if (-not $expected -or $expected.ToLower() -ne $actual) { throw "SHA256 mismatch for $($wheel.name): expected $expected, got $actual" }
Say "release $($rel.tag_name): $($wheel.name) SHA256 OK"
}

# ------------------------------------------------------------------ install
uv tool install --force --python 3.13 "$whlPath"
if ($LASTEXITCODE -ne 0) { throw "uv tool install failed" }
$bin = (uv tool dir --bin).Trim()
$exe = Join-Path $bin "kompas-mcp.exe"
if (-not (Test-Path $exe)) { throw "kompas-mcp.exe not found in $bin" }
Remove-Item $tmp -Recurse -Force
Say "installed: $exe"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if (-not (($userPath -split ';') -contains $bin)) {
    uv tool update-shell                 # adds the uv tools folder to the user's PATH (new terminals)
    Say "added $bin to PATH: open a new terminal to run 'kompas-mcp doctor --live'"
}
& $exe doctor

# ------------------------------------------------------------------ folders the server may use
if (-not $Roots) {
    $default = [Environment]::GetFolderPath("MyDocuments")
    if ($Yes) { $Roots = $default } else {
        $r = Read-Host "Folders kompas-mcp may open/save (separate with ';') [$default]"
        $Roots = if ($r) { $r } else { $default }
    }
}

# ------------------------------------------------------------------ MCP clients
$want = @($Clients -split '[,; ]+' | Where-Object { $_ })
$list = @(& $exe connect --list 2>$null)
if ($LASTEXITCODE -ne 0) { throw "kompas-mcp $($rel.tag_name) has no 'connect' command: use the install.ps1 attached to that release" }
$found = @($list | ForEach-Object { $f = $_ -split "`t"; [pscustomobject]@{ id = $f[0]; status = $f[1]; title = $f[2] } } |
    Where-Object { $_.status -ne "not found" })
$picked = @()
foreach ($c in $found) {
    if ($want.Count) { if ($want -contains $c.id) { $picked += $c.id } }
    elseif (Ask "Connect kompas-mcp to $($c.title)?") { $picked += $c.id }
}
foreach ($w in $want) {
    if ($w -ne "none" -and -not ($found.id -contains $w)) { Say "WARNING: client '$w' is not found on this computer" }
}
if ($picked.Count) {
    & $exe connect @picked --roots $Roots --command $exe
} elseif (-not $found.Count) {
    Say "No known MCP client found. Settings block for any MCP client:"
    & $exe connect --print --roots $Roots --command $exe
}

Say "Ready. Start KOMPAS-3D yourself, restart the AI client and ask e.g. 'show KOMPAS status'."
Say "Later: 'kompas-mcp connect' lists clients, 'kompas-mcp connect <id>' adds one."
Say "Uninstall:  $Self -Uninstall"

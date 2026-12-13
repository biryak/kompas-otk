# Presses a button in a KOMPAS message box (WPF, read through UI Automation) — ONLY when its text matches -TextLike —
# and writes a line "ui:pressed_<button>" (time, window, text, PID) to the same audit file the server uses
# (perf 6b698fd P3: a box closed by a script the audit did not show preceded the KOMPAS crashes of 27-28.11).
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\press_box.ps1 -TextLike "*kompas-mcp-tutorials*Сборка_p46*" -Button No
# Button: No | Yes | Cancel. -KompasPid limits it to one KOMPAS process; without it EVERY KOMPAS process is searched (the
# attached one, the agents' and workers' own). Prints what it did; exit 1 when no window matched (nothing is pressed).
param([Parameter(Mandatory)][string]$TextLike, [ValidateSet('No', 'Yes', 'Cancel')][string]$Button = 'No', [int]$KompasPid = 0)
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$procs = @(Get-Process -Name KOMPAS -ErrorAction SilentlyContinue | Where-Object { $KompasPid -eq 0 -or $_.Id -eq $KompasPid })
if ($procs.Count -eq 0) { 'KOMPAS is not running'; exit 1 }
Add-Type @"
using System; using System.Collections.Generic; using System.Runtime.InteropServices;
public class PB {
 public delegate bool EP(IntPtr h, IntPtr l);
 [DllImport("user32.dll")] static extern bool EnumWindows(EP cb, IntPtr l);
 [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h, out uint pid);
 [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
 [DllImport("user32.dll")] static extern IntPtr GetWindow(IntPtr h, uint c);
 public static List<long> Owned(uint want) { var r = new List<long>();
  EnumWindows((h, l) => { uint pid; GetWindowThreadProcessId(h, out pid);
   if (pid == want && IsWindowVisible(h) && GetWindow(h, 4) != IntPtr.Zero) r.Add(h.ToInt64()); return true; }, IntPtr.Zero);
  return r; }
}
"@
$id = @{ No = '|BtnNo'; Yes = '|BtnYes'; Cancel = '|BtnCancel' }[$Button]
$wins = foreach ($kp in $procs) { foreach ($w in [PB]::Owned([uint32]$kp.Id)) { [pscustomobject]@{ h = $w; pid = $kp.Id } } }
foreach ($win in $wins) {
  $h = $win.h
  $e = [System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]$h)
  $text = ($e.FindAll([System.Windows.Automation.TreeScope]::Descendants,
      (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ControlTypeProperty,
        [System.Windows.Automation.ControlType]::Text))) | ForEach-Object { $_.Current.Name } | Where-Object { $_ }) -join ' '
  if ($text -notlike $TextLike) { continue }
  $btn = $e.FindAll([System.Windows.Automation.TreeScope]::Descendants,
    (New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::AutomationIdProperty, $id)))
  if ($btn.Count -eq 0) { "window $h matches but has no $id"; continue }
  $btn[0].GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke()
  $dir = if ($env:KOMPAS_MCP_AUDIT_DIR) { $env:KOMPAS_MCP_AUDIT_DIR } else { Join-Path $env:LOCALAPPDATA 'kompas-mcp\audit' }
  New-Item -ItemType Directory -Force $dir | Out-Null
  $rec = [ordered]@{ ts = (Get-Date).ToString('yyyy-MM-ddTHH:mm:ss'); method = "ui:pressed_$($Button.ToLower())"
    mutating = $false; outcome = 'ok'; params = [ordered]@{ pid = $win.pid; hwnd = $h; text = $text; by = 'tools/press_box.ps1' } }
  $line = ($rec | ConvertTo-Json -Compress -Depth 4)
  [System.IO.File]::AppendAllText((Join-Path $dir ("audit-" + (Get-Date).ToString('yyyyMMdd') + ".jsonl")), $line + "`n",
    (New-Object System.Text.UTF8Encoding($false)))
  "pressed $Button in window $h : $text"
  exit 0
}
'no window matched'; exit 1

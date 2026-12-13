"""«Перестроить чертеж?» answered «Да» through UI Automation (Т.6, lesson 7, gap 9; the user's decision 26.11.2026).

KOMPAS asks it in a WPF window (HwndWrapper[…], owned by its main window) when a drawing whose model changed becomes
active — asynchronously, after the API call that caused it returned, so IApplication.HideMessage set around the call
did not reach it (probes 24–26.11: holding the answer, activating or rebuilding the drawing first — each missed some
cases). Win32 cannot read a WPF window's text: UI Automation can. PowerShell's System.Windows.Automation does it
without a new dependency; it is started only when a candidate window is there, once for all of them.

Only that question is answered «Да» (the views follow the model IN MEMORY, the file is not touched); the windows are
identified by their handles and text, nothing else in KOMPAS is clicked.

One more question is answered, and only «Нет» (full live run 02.12.2026; the owner's decision 03.12.2026): «Для
обновления данных в спецификации необходимо перестроить и сохранить связанную сборку. Открыть сборку?» — a
specification asks it when it becomes
active and its assembly's drawing was rebuilt after the assembly was saved (seen when KOMPAS had not asked «Перестроить
чертеж?» earlier, e.g. with one more document open). «Нет» opens and changes nothing; left unanswered, the box stopped
every later call with MODAL_DIALOG, and no call can answer it."""

from __future__ import annotations

import json
import subprocess
from typing import Any

# the window handles are the script's only input, passed as arguments (numbers): nothing is built into the script.
# Only Text and Button elements are walked (perf 7f4dbfc P2: TrueCondition walked every element of a window).
_SCRIPT = r"""
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$A = [System.Windows.Automation.AutomationElement]
$T = [System.Windows.Automation.TreeScope]
$P = [System.Windows.Automation.AutomationElement]::ControlTypeProperty
$CT = [System.Windows.Automation.ControlType]
$cond = New-Object System.Windows.Automation.OrCondition(
  (New-Object System.Windows.Automation.PropertyCondition($P, $CT::Text)),
  (New-Object System.Windows.Automation.PropertyCondition($P, $CT::Button)))
$res = @()
foreach ($h in $args) {
  $texts = @(); $yes = $null; $no = $null; $ok = $null
  try {
    $w = $A::FromHandle([IntPtr][long]$h)
    foreach ($e in $w.FindAll($T::Descendants, $cond)) {
      $n = $e.Current.Name
      if ($e.Current.ControlType -eq $CT::Text -and $n) { $texts += $n }
      if ($e.Current.ControlType -eq $CT::Button -and $n -eq 'Да') { $yes = $e }
      if ($e.Current.ControlType -eq $CT::Button -and $n -eq 'Нет') { $no = $e }
      if ($e.Current.ControlType -eq $CT::Button -and ($n -eq 'OK' -or $n -eq 'ОК')) { $ok = $e }
    }
  } catch { }
  $all = $texts -join ' '
  $pressed = $false; $answer = $null
  if ($all -match 'Перестроить чертеж\?' -and $yes -ne $null) {
    $yes.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); $pressed = $true
    $answer = 'yes'
  } elseif ($all -match 'в спецификации' -and $all -match 'Открыть сборку\?' -and $no -ne $null) {
    $no.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); $pressed = $true
    $answer = 'no'
  } elseif ($all -match 'Ошибка загрузки Справочника' -and $ok -ne $null) {
    $ok.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern).Invoke(); $pressed = $true
    $answer = 'ok'
  }
  $res += @{ hwnd = [long]$h; text = $all; pressed = $pressed; answer = $answer }
}
ConvertTo-Json -Compress -InputObject @($res)
"""

REBUILD_Q = "Перестроить чертеж?"


def answer_rebuild_prompts(hwnds: list[int], timeout_s: float = 20.0) -> list[dict[str, Any]]:
    """Read the windows `hwnds` in ONE PowerShell; each that asks «Перестроить чертеж?» gets «Да», a specification's
    «Открыть сборку?» gets «Нет». Returns [{"hwnd", "text", "pressed", "answer": "yes" | "no" | None}] — [] when they
    could not be read."""
    if not hwnds:
        return []
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command",
                            "& {" + _SCRIPT + "}", *(str(int(h)) for h in hwnds)],
                           capture_output=True, timeout=timeout_s, check=False)
        out = r.stdout.decode("utf-8", errors="replace").strip().splitlines()
        got = json.loads(out[-1]) if out else []
        return got if isinstance(got, list) else [got]
    except (OSError, subprocess.SubprocessError, ValueError):
        return []


def answer_rebuild_prompt(hwnd: int, timeout_s: float = 20.0) -> dict[str, Any] | None:
    got = answer_rebuild_prompts([hwnd], timeout_s)
    return got[0] if got else None


def drawing_of(text: str) -> str | None:
    """«Изменена модель, отображаемая в чертеже "X.cdw". Перестроить чертеж?» -> X.cdw"""
    a, b = text.find('"'), text.rfind('"')
    return text[a + 1:b] if 0 <= a < b else None

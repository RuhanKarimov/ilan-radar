"""Windows toast through PowerShell. The text travels in environment variables, never inside the script."""
import logging
import os
import subprocess

log = logging.getLogger("notify")

_SCRIPT = r"""
[void][Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType=WindowsRuntime]
$x = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$t = $x.GetElementsByTagName('text')
[void]$t.Item(0).AppendChild($x.CreateTextNode($env:IR_TITLE))
[void]$t.Item(1).AppendChild($x.CreateTextNode($env:IR_BODY))
$id = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($id).Show([Windows.UI.Notifications.ToastNotification]::new($x))
"""


def toast(title: str, body: str) -> None:
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _SCRIPT], timeout=30, check=True, capture_output=True,
                       env={**os.environ, "IR_TITLE": title, "IR_BODY": body}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as e:
        log.warning("toast failed: %s", type(e).__name__)

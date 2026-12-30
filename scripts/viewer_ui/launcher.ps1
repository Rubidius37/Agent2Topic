$ErrorActionPreference = "Stop"
if ($env:A2T_ACTION -eq "shortcut") {
    $shell = New-Object -ComObject WScript.Shell
    $path = $env:A2T_LINK
    if (-not $path) { $path = Join-Path ($shell.SpecialFolders.Item("Desktop")) "$env:A2T_NAME.lnk" }
    if (Test-Path -LiteralPath $path) { throw "Shortcut already exists." }
    $link = $shell.CreateShortcut($path)
    $link.TargetPath = $env:A2T_PROGRAM
    $link.Arguments = $env:A2T_ARGS
    $link.WorkingDirectory = $env:A2T_DIRECTORY
    $link.IconLocation = "$env:A2T_ICON,0"
    $link.Save()
    Write-Output $path
    return
}

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[Windows.Forms.Application]::EnableVisualStyles()
$menu = New-Object Windows.Forms.ContextMenuStrip
$tray = New-Object Windows.Forms.NotifyIcon
$image = New-Object Drawing.Icon($env:A2T_ICON, 32, 32)
$ko = [Globalization.CultureInfo]::CurrentUICulture.TwoLetterISOLanguageName -eq "ko"
try {
    $tray.Icon = $image
    $tray.Text = "Agent2Topic"
    $tray.ContextMenuStrip = $menu
    $open = $menu.Items.Add($(if ($ko) { "대시보드 열기" } else { "Open dashboard" }))
    $quit = $menu.Items.Add($(if ($ko) { "트레이 종료" } else { "Exit tray" }))
    $launch = {
        Start-Process -FilePath $env:A2T_PROGRAM -ArgumentList $env:A2T_ARGS -WorkingDirectory $env:A2T_DIRECTORY -WindowStyle Hidden
    }
    $open.add_Click($launch)
    $tray.add_DoubleClick($launch)
    $quit.add_Click({ [Windows.Forms.Application]::ExitThread() })
    $tray.Visible = $true
    [Windows.Forms.Application]::Run()
} finally {
    $tray.Visible = $false
    $tray.Dispose()
    $menu.Dispose()
    $image.Dispose()
}

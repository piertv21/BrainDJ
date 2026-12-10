#Requires AutoHotkey v2.0
#NoTrayIcon
#SingleInstance Off  ; each BrainDJ process owns one bridge; it exits on stdin EOF. Force cannot close a bridge blocked in ReadLine and shows a dialog.
; BrainDJ -> VirtualDJ bridge. Reads one AutoHotkey key string per line on stdin (e.g. "^+p"),
; sends it to the VirtualDJ window without activating it, answers "ok" or "err <message>" on stdout.
; Usage: AutoHotkey64.exe vdj_bridge.ahk [WinTitle]   (default: ahk_exe virtualdj.exe)

target := A_Args.Length ? A_Args[1] : "ahk_exe virtualdj.exe"
stdin := FileOpen("*", "r", "UTF-8")
SetKeyDelay 10, 10

Loop {
    keys := stdin.ReadLine()
    if (keys = "") {
        if stdin.AtEOF
            ExitApp
        continue
    }
    try {
        ControlSend keys, , target
        FileAppend "ok`n", "*", "UTF-8-RAW"
    } catch as e {
        FileAppend "err " StrReplace(e.Message, "`n", " ") "`n", "*", "UTF-8-RAW"
    }
}

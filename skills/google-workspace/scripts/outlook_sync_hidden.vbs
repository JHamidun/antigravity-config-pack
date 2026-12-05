' Запуск синка Outlook -> Google Календарь полностью без окна.
' Причина: у задачи планировщика Hidden=True при интерактивном входе
' консоль всё равно моргает раз в 20 минут. WScript.Shell.Run с режимом 0
' прячет окно гарантированно, в отличие от настройки задачи.
' Откат: вернуть в задаче действие на outlook_sync.cmd.
Dim sh, fso, here
Set sh  = CreateObject("WScript.Shell")
Set fso = CreateObject("Scripting.FileSystemObject")
here = fso.GetParentFolderName(WScript.ScriptFullName)
' 0 = скрытое окно, True = дождаться завершения (чтобы задача видела код возврата)
WScript.Quit sh.Run("""" & here & "\outlook_sync.cmd""", 0, True)

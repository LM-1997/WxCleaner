"""Move files to the operating system's recycle bin."""

import sys


def recycle_file(path):
    if sys.platform != "win32":
        from send2trash import send2trash

        send2trash(str(path))
        return

    import pythoncom
    import pywintypes
    import win32file
    from win32com.shell import shell, shellcon

    if win32file.GetDriveType(path.anchor) not in (2, 3):
        raise OSError(f"此磁盘无法安全使用回收站：{path}")
    pythoncom.CoInitialize()
    try:
        operation = pythoncom.CoCreateInstance(
            shell.CLSID_FileOperation, None, pythoncom.CLSCTX_ALL, shell.IID_IFileOperation
        )
        recycle_on_delete = 0x00080000
        early_failure = 0x00100000
        operation.SetOperationFlags(
            shellcon.FOF_ALLOWUNDO | shellcon.FOF_SILENT | shellcon.FOF_NOERRORUI
            | recycle_on_delete | early_failure
        )
        item = shell.SHCreateItemFromParsingName(str(path), None, shell.IID_IShellItem)
        operation.DeleteItem(item, None)
        operation.PerformOperations()
        if operation.GetAnyOperationsAborted() or path.exists():
            raise OSError(f"未能移到回收站：{path}")
    except pywintypes.com_error as error:
        raise OSError(f"未能移到回收站：{path}") from error
    finally:
        pythoncom.CoUninitialize()

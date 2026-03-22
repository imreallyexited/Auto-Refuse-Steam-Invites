import atexit
import ctypes
import os
import sys
import threading
import winreg
from ctypes import wintypes

TITLE = "Auto-Refuse-Steam-Invites"
ICON = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ARSI.ico")
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

WM_COMMAND, WM_LBUTTONUP, WM_RBUTTONUP, WM_TRAY = 0x111, 0x202, 0x205, 0x8000
NIM_ADD, NIM_MODIFY, NIM_DELETE = 0, 1, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
MF_CHECKED = 8
TPM_RIGHTBUTTON = 2
CTRL_CLOSE_EVENT = 2

user32 = ctypes.WinDLL("user32")
shell32 = ctypes.WinDLL("shell32")
kernel32 = ctypes.WinDLL("kernel32")

LRESULT = ctypes.c_ssize_t
WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
CTRLPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

class WNDCLASS(ctypes.Structure):
    _fields_ = [("style", wintypes.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int), ("hInstance", wintypes.HINSTANCE), ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE), ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR), ("lpszClassName", wintypes.LPCWSTR)]

class NOTIFYICONDATA(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("hWnd", wintypes.HWND), ("uID", wintypes.UINT),
                ("uFlags", wintypes.UINT), ("uCallbackMessage", wintypes.UINT), ("hIcon", wintypes.HICON),
                ("szTip", wintypes.WCHAR * 128), ("dwState", wintypes.DWORD), ("dwStateMask", wintypes.DWORD),
                ("szInfo", wintypes.WCHAR * 256), ("uVersion", wintypes.UINT), ("szInfoTitle", wintypes.WCHAR * 64),
                ("dwInfoFlags", wintypes.DWORD), ("guidItem", ctypes.c_byte * 16), ("hBalloonIcon", wintypes.HICON)]

kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE
shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(NOTIFYICONDATA)]
shell32.ExtractIconExW.argtypes = [wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(wintypes.HICON),
                                   ctypes.POINTER(wintypes.HICON), wintypes.UINT]
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
user32.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
                                   ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                   wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID]
user32.CreateWindowExW.restype = wintypes.HWND
user32.CreatePopupMenu.restype = wintypes.HMENU
user32.AppendMenuW.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_size_t, wintypes.LPCWSTR]
user32.DestroyMenu.argtypes = [wintypes.HMENU]
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.TrackPopupMenu.argtypes = [wintypes.HMENU, wintypes.UINT, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                                  wintypes.HWND, wintypes.LPVOID]

class Icon:
    def __init__(self, menu):
        self.menu = menu
        self.items = []
        self.data = NOTIFYICONDATA(cbSize=ctypes.sizeof(NOTIFYICONDATA), uID=1, uCallbackMessage=WM_TRAY,
                                   uFlags=NIF_MESSAGE | NIF_ICON | NIF_TIP, szTip=f"{TITLE}\nConnecting...")
        self.window_procedure = WNDPROC(self.handle)
        # Closing the console window skips atexit.
        self.console_handler = CTRLPROC(lambda event: event >= CTRL_CLOSE_EVENT and self.remove())
        kernel32.SetConsoleCtrlHandler(self.console_handler, True)
        atexit.register(self.remove)
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        module = kernel32.GetModuleHandleW(None)
        window_class = WNDCLASS(lpfnWndProc=self.window_procedure, hInstance=module, lpszClassName=TITLE)
        user32.RegisterClassW(ctypes.byref(window_class))
        self.taskbar_created = user32.RegisterWindowMessageW("TaskbarCreated")
        icon = wintypes.HICON()
        shell32.ExtractIconExW(ICON, 0, None, ctypes.byref(icon), 1)
        self.data.hIcon = icon
        self.data.hWnd = user32.CreateWindowExW(0, TITLE, TITLE, 0, 0, 0, 0, 0, None, None, module, None)
        self.notify(NIM_ADD)
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            user32.DispatchMessageW(ctypes.byref(msg))

    def notify(self, operation):
        shell32.Shell_NotifyIconW(operation, ctypes.byref(self.data))

    def handle(self, window, message, wparam, lparam):
        if message == WM_TRAY and lparam in (WM_LBUTTONUP, WM_RBUTTONUP):
            self.show_menu()
        elif message == WM_COMMAND:
            self.items[(wparam & 0xFFFF) - 1][1]()
        elif message == self.taskbar_created:
            self.notify(NIM_ADD)
        else:
            return user32.DefWindowProcW(window, message, wparam, lparam)
        return 0

    def show_menu(self):
        self.items = self.menu()
        popup = user32.CreatePopupMenu()
        for number, (text, _, checked) in enumerate(self.items, 1):
            user32.AppendMenuW(popup, MF_CHECKED if checked else 0, number, text)
        point = wintypes.POINT()
        user32.GetCursorPos(ctypes.byref(point))
        # Without this the menu stays open when the user clicks elsewhere.
        user32.SetForegroundWindow(self.data.hWnd)
        user32.TrackPopupMenu(popup, TPM_RIGHTBUTTON, point.x, point.y, 0, self.data.hWnd, None)
        user32.DestroyMenu(popup)

    def status(self, text):
        self.data.szTip = f"{TITLE}\n{text}"[:127]
        self.notify(NIM_MODIFY)

    def remove(self):
        self.notify(NIM_DELETE)

def autostart_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    python = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    return f'"{python}" "{os.path.abspath(sys.argv[0])}" --background'

def starts_with_windows():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, TITLE)[0] == autostart_command()
    except OSError:
        return False

def toggle_autostart():
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
        if starts_with_windows():
            winreg.DeleteValue(key, TITLE)
        else:
            winreg.SetValueEx(key, TITLE, 0, winreg.REG_SZ, autostart_command())


import subprocess
import os

def open_app(app_name):

    apps = {
        "notepad": "notepad.exe",
        "calculator": "calc.exe",
        "file explorer": "explorer.exe",
        "paint": "mspaint.exe",
        "task manager": "taskmgr.exe",
        "chrome": "chrome.exe",
        "vscode": "code"
    }

    app_name = app_name.lower()

    if app_name not in apps:
        return "Application is not supported yet, sir."

    try:
        if app_name == "vscode":
            subprocess.Popen(["code.cmd"], shell=False)
        else:
            os.startfile(apps[app_name])

        return f"Opening {app_name}, sir."

    except OSError:
        return f"Unable to open {app_name}, sir."


# Test computer control
if __name__ == "__main__":
    app = input("Application: ")
    print(open_app(app))

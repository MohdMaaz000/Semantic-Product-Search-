# VS Code Setup Instructions (Optional)

If you want to remove the red import errors from VS Code IDE (they're not actual errors - the app works fine):

## Method 1: Select Virtual Environment in VS Code (Easiest)

1. Open VS Code Command Palette: **Ctrl+Shift+P**
2. Type: **Python: Select Interpreter**
3. Choose: **./\.venv/Scripts/python.exe**
4. VS Code will re-index and errors will disappear

## Method 2: Configure in Settings

1. Open VS Code Settings: **Ctrl+,**
2. Search for: `python.defaultInterpreterPath`
3. Set value to: `.\.venv\Scripts\python.exe`
4. Reload VS Code window

## Method 3: Via .vscode/settings.json

Create or edit `.vscode/settings.json`:
```json
{
    "python.defaultInterpreterPath": "${workspaceFolder}/.venv/Scripts/python.exe",
    "python.linting.enabled": true,
    "python.linting.pylintEnabled": false,
    "[python]": {
        "editor.formatOnSave": true
    }
}
```

---

## Important Note

These IDE errors are **cosmetic only** - they don't affect the running app:
- ✅ All packages ARE installed in `.venv`
- ✅ Elasticsearch connection test PASSED
- ✅ App launches and works correctly
- ✅ CLI commands execute successfully

The errors appear because VS Code's Python extension hasn't been told which Python interpreter to use.

---

## If You Don't Care About IDE Errors

You can ignore them - just run:
```powershell
.\run.ps1
```

The app will work perfectly! 🚀

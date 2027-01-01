---
name: portable-windows-path-input
description: Use when a Windows tool accepts a folder or file path typed or pasted by a user into a CLI, TUI, GUI, config, or shortcut. Normalize quotes, backticks, escaped quotes, file: URIs, environment variables, tilde, WSL /mnt paths, forward slashes, and relative paths, then validate the directory without resolving symlinks.
---
# Portable Windows Path Input

## When to use
- A user pastes a path copied from Explorer, PowerShell, cmd, VS Code, a browser address bar, WSL, or documentation.
- The same path field receives `file:///C:/...`, `C:/dir`, `"C:\dir"`, `%USERPROFILE%\proj`, `$env:USERPROFILE%\proj`, `~/proj`, or `/mnt/c/proj`.
- Validation must distinguish missing paths, files where a directory is expected, and unreadable directories.

## Why it is universally useful
Windows users constantly paste path text in formats produced by different shells and tools. Every CLI installer, project manager, backup tool, and GUI form benefits from one normalization function that accepts all common spellings, rejects control characters, and returns a predictable absolute path instead of failing with "path not found" for a quoted string.

## Procedure
1. Strip wrappers first (`services/validator.py` reference):
   - Trim whitespace. Handle escaped outer quotes (`\"..."` or `\'...'`, length at least 4).
   - Remove leading quote characters when the matching closing quote leaves only spaces or a trailing separator, then strip remaining double quotes, paired single quotes, and paired backticks.
   - Reject an empty result and any control character with `ord(char) < 32`. Inputs such as `""`, `''`, `` ` ` ``, and `" "` must fail.
2. Decode URI and environment syntax, in this order:
   - If the raw text starts with `file:` (case-insensitive): `urlparse`, require scheme `file`, convert with `url2pathname(parsed.path)`. Ignore `localhost`; when the netloc matches `[A-Za-z]:`, return `netloc + path` (`file://C:/dir` → `C:\dir`); any other non-empty netloc becomes a UNC path `\\server\path`.
   - Expand `%NAME%`, `${NAME}`, `${env:NAME}`, `$NAME`, and `$env:NAME` with `os.environ.get(name, original_token)` so unresolved tokens stay visible; then run `os.path.expandvars` and `os.path.expanduser`. Reject empty results again.
   - On Windows only, convert `/mnt/<drive>/...` to `<DRIVE>:\...` with forward slashes replaced by backslashes.
3. Normalize and absolutize:
   - On Windows apply `os.path.normpath` (collapses doubled backslashes and forward slashes).
   - Construct `Path(raw)`; if not absolute, convert with `os.path.abspath(raw)`; return `Path(os.path.abspath(path))`.
   - Do not call `.resolve()` or require existence here; symlinks and mapped drives keep their user-visible spelling. Raise one validation error type for malformed paths.
4. Validate the directory separately:
   - Check `path.exists()`, then `path.is_dir()`, then readability by evaluating `next(iter(path.iterdir()), None)` and catching `PermissionError` / `OSError` with distinct messages.
   - Relative paths resolve against the current working directory at validation time.
5. Validate names with the same rigor: trim, reject empty, reject length above `100`, reject characters with `ord < 32`.

## Pitfalls
- Do not use `Path.resolve()` for input normalization unless symlink resolution is a requirement; it can change the path the user sees.
- A `file:` URI with a drive in the netloc (`file://C:/x`) needs explicit handling; generic URI parsers produce a confusing path.
- Keep the WSL conversion Windows-only; on POSIX `/mnt/c/...` is a real path.
- `%VAR%` and `$env:VAR` are not handled by `os.path.expandvars` on every platform; expand them explicitly before calling it.
- Leftover quote characters after stripping indicate malformed input; test wrappers separately from environment expansion.

## Verification
- Reference unit tests (`opencode manager`, `tests/unit/test_validator.py`, 23 tests): quotes, extra quotes and spaces, backticks, escaped outer quotes, forward slashes, `file:` URI, `file://localhost/`, `file://C:/` drive netloc, all five environment variable syntaxes, quote-only rejection, control characters, doubled backslashes, quoted trailing separator, WSL `/mnt/<drive>/...`, relative path resolution, missing/file/empty rejections, name checks.
- Run: `.\.venv\Scripts\python.exe -m pytest tests/unit/test_validator.py -q`.

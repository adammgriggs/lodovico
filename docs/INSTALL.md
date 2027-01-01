# Checking a Windows or Mac install

The install steps themselves are in the README, under **Installing**.
For a walkthrough of a working session, see [MANUAL.md](MANUAL.md).
This page is the check you run afterwards, and the problems that show up
on Windows and on a Mac.

Lodovico is a Python program. There is no separate `.exe` installer and no
Mac app to drag into Applications. You install it with `pip` into a
virtual environment (a private folder of libraries), then run `lodovico`.

## Supported Python versions

Python **3.11, 3.12, 3.13, 3.14 and 3.15** work, on Windows, macOS and
Linux (Intel and Apple silicon). The automatic checks on GitHub (on every pull request)
currently install and check Python 3.11 and 3.12 on all three systems.
Python 3.13, 3.14 and 3.15 have been checked by hand on Linux; the wider
automatic checks are prepared but not yet switched on.
Python 3.10 and older do not work. A brand-new Python (a release newer than
3.15) usually works too, because each library only needs a ready-made
package for it.

If one library has no ready-made package yet for the newest Python, the
install still has to succeed. That is why ONNX Runtime (the symbol model's
engine) is optional on Python 3.15: there Lodovico runs the symbol model with its own
small built-in reader. Results are the same; it is somewhat slower
(a staff strip takes about a third of a second instead of a few hundredths).
`lodovico install-check` shows this as a NOTE, not a failure.

## Check the install

From the virtual environment:

```text
lodovico install-check
```

You want the last line to say **Install check passed.**

Each line above that is one piece:

* **OK** means that piece is there.
* **NOTE** is worth reading, but the install can still be used.
* **FAIL** means something is missing or too old. The line says what to do.

Add `--json` if another program needs the same report as data.

If the `lodovico` command itself is not found, the install may still be
fine and only the terminal is looking in the wrong place. Try:

```text
python -m lodovico install-check
```

(`py -3.11 -m lodovico install-check` on Windows if `python` is not the one you just installed.)

## What is being checked

* Python is 3.11 or newer.
* The libraries Lodovico needs can each be loaded (images, PDF pages, MEI,
  the symbol model, the screens).
* These files were copied in by the install, and are not empty stubs:
  * the MEI schema
  * the symbol model (`symbols-1`)
  * the screens (the page, the program, and the styling)
* The `lodovico` command sits next to the Python you are using.

A **NOTE** also appears if you are not inside a virtual environment, if
Windows is using the Microsoft Store's Python shortcut, or if Lodovico was
installed in a very long Windows folder path.

## Windows

1. Install Python from <https://www.python.org/downloads/windows/>.
   In the installer, tick **Add python.exe to PATH**.
   Do not use the Python that only opens the Microsoft Store.
2. Open PowerShell in the folder that contains `pyproject.toml` and paste
   these four lines (this is the whole recipe; it uses whichever Python 3.11
   or newer `py` finds, including one from the Python install manager):

   ```powershell
   py -3 -m venv lodovico-env
   .\lodovico-env\Scripts\Activate.ps1
   python -m pip install --upgrade pip
   python -m pip install .
   lodovico install-check
   ```

   The last line of the answer should be **Install check passed.** If you
   have several Pythons, name one, for example `py -3.14 -m venv lodovico-env`.
3. If PowerShell refuses to run `Activate.ps1`, run this once, then try again:

   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   ```

4. Next time, activate the same environment before you use `lodovico`.
   Opening a new PowerShell does not keep it activated. `lodovico-env` is
   the environment folder created during installation. If you created it
   somewhere else, use your own folder.
5. If a library fails to load and the folder path is very long, move the
   project somewhere short (for example `C:\Lodovico`) and install again.

## macOS

1. Install Python (3.11 to 3.15) from <https://www.python.org/downloads/macos/>,
   or with Homebrew: `brew install python`.
   The Python that comes with an older macOS is often too old.
   `python3 --version` must show 3.11 or newer before you continue.
2. In Terminal, from the folder that contains `pyproject.toml`:

   ```bash
   python3 -m venv lodovico-env
   source lodovico-env/bin/activate
   python -m pip install .
   lodovico install-check
   ```

3. Apple silicon (M1 and later) and Intel Macs both work. The libraries
   have ready-made packages for both, so you do not need a compiler.
   If `install-check` says a library did not load, install again from
   this folder rather than mixing in a copy of Python from somewhere else.
4. Next time, run `source lodovico-env/bin/activate` in a terminal before
   you use `lodovico`. That folder is the environment created during
   installation. If you created it somewhere else, use your own folder.

## Optional tools for training the reader

The default-style generator needs LilyPond 2.26, installed separately.
Pass `--lilypond PATH` if the program is not on your command path.
Running the Lodovico app itself does not need LilyPond. See
[REBUILD_TRAINING.md](REBUILD_TRAINING.md).

## Automatic checks

Every pull request is installed from scratch on a Windows computer, a Mac,
and a Linux computer, on Python 3.11 and 3.12. The install is a
real packaged copy (a wheel), not a developer checkout, and then
`lodovico install-check` has to pass. That is the file
`.github/workflows/install.yml`.

Those computers are GitHub's, not yours. They do not see your scans or
editions. If GitHub Actions is turned off for this private repository,
the file is still there, but the check will not run until Actions is enabled.

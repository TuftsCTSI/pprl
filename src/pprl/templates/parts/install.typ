== #step[$step_install_uv.] Install uv$pprl_install_uv

uv is a tool that installs pprl and what it needs, without changing your computer's own Python. You install it, and run pprl, in a terminal: a window where you type commands and press Enter to run each one.

- On Windows, open PowerShell from the Start menu. Its prompt starts with #code("PS").
- On macOS, open Terminal, in Applications > Utilities.
- On Linux, open your system's terminal.

Later steps open a terminal in a folder. On Windows, open the folder in File Explorer, type #code("powershell") in its address bar, and press Enter. On macOS, right-click the folder in Finder and choose New Terminal at Folder. On Linux, right-click in the folder in your file manager and choose Open in Terminal.

Check whether uv is installed already:

#cmd($uv_version)

If it shows a version, uv is installed: go on to step $step_install. Otherwise, install it. On Windows, run:

#cmd($uv_install_windows)

On macOS or Linux, run:

#cmd($uv_install_unix)

Then open a new terminal, and run #ic($uv_version) again: it shows a version.$install_help

== #step[$step_install.] Install pprl$pprl_install

Install pprl $release:

#cmd($install)

Open a new terminal, and run #ic("pprl"): it lists its commands. If the terminal says that #ic("pprl") is not found, run #ic($uv_update_shell), open a new terminal, and try again.$install_help

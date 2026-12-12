== #step[$step_install_uv.] Install uv$pprl_install_uv

uv is a tool that installs Python and any packages the software needs.

To check if uv is already installed:

#cmd($uv_version)

If it shows a version, uv is installed: go on to step $step_install. Otherwise, install it as uv's installation page describes: $uv_install

Then open a new terminal, and run #ic($uv_version) again: it should show a version.$install_help

== #step[$step_install.] Install pprl$pprl_install

Install pprl $release:

#cmd($install)

Open a new terminal, and run #ic("pprl"): it lists its commands. If the terminal says that #ic("pprl") is not found, run #ic($uv_update_shell), open a new terminal, and try again.$install_help

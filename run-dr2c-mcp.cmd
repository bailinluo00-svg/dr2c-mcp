@echo off
rem ASCII-only launcher. Registers as the MCP command.
setlocal
set "HERE=%~dp0"
pushd "%HERE%"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
python "server.py"
popd

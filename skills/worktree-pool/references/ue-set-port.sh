#!/usr/bin/env bash
# 认领后钩子样例，适用于使用 Git Bash 的 Windows UE 编辑器。
set -eu

port=${WT_POOL_CFG_PORT:?请在该池配置 PORT}
[[ $port =~ ^[0-9]{1,5}$ ]] && ((10#$port >= 1 && 10#$port <= 65535)) || {
  printf 'UE ServerPort 无效：%s\n' "$port" >&2
  exit 1
}
ini="${WT_POOL_PATH:?缺少 WT_POOL_PATH}/Saved/Config/WindowsEditor/EditorPerProjectUserSettings.ini"
section='[/Script/UnrealEd.LevelEditorPlaySettings]'
mkdir -p -- "$(dirname -- "$ini")"
if [ -f "$ini" ] && grep -q '^ServerPort=' "$ini"; then
  # GNU sed 的 -b 避免在 Git Bash 中转换引擎写入的 CRLF。只替换数字。
  sed -b -i "s/^ServerPort=[0-9]*/ServerPort=$port/" "$ini"
elif [ -f "$ini" ] && grep -qF "$section" "$ini"; then
  sed -b -i "/^\[\/Script\/UnrealEd.LevelEditorPlaySettings\]/a ServerPort=$port\r" "$ini"
else
  printf '\r\n%s\r\nServerPort=%s\r\n' "$section" "$port" >> "$ini"
fi

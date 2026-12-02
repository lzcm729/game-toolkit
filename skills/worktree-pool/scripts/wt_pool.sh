#!/usr/bin/env bash
# 从主工作区或它登记的 worktree 运行。配置与命令见本 skill 的 SKILL.md。
set -o pipefail

die() { printf 'wt_pool: %s\n' "$*" >&2; exit 1; }

usage() {
  cat <<'EOF'
用法：wt_pool.sh [--config <路径>] [命令]（默认 list）
  list
  setup
  claim <池> <路名> <新分支> <起点>
  claim <池> <路名> <已有分支>
  claim <池> <路名> - <起点>
  release <池> (--lease <号> | --lane <路名> | --force)
EOF
}

worktrees=() worktree_locked=()
read_worktrees() {
  local field index=-1
  # NUL 分隔保留路径里的空格和非 ASCII 字符。主工作区排第一。
  while IFS= read -r -d '' field; do
    case "$field" in
      'worktree '*)
        index=$((index + 1))
        worktrees[index]=${field#worktree }
        worktree_locked[index]=no ;;
      locked|'locked '*) worktree_locked[index]=yes ;;
    esac
  done < <(git worktree list --porcelain -z)
  [ "$index" -ge 0 ] || die '请从主工作区或它登记的 worktree 运行'
  repo="$(cd -P -- "${worktrees[0]}" && pwd -P)" || die '找不到主工作区'
  repo_common="$(git -C "$repo" rev-parse --path-format=absolute --git-common-dir)" ||
    die '找不到主仓库的 Git 公共目录'
  state_dir="$repo/.claude/worktrees"
}

pool_names=() pool_paths=() entry_pools=() entry_keys=() entry_values=()
read_config() {
  local line name='' key value index=-1 line_no=0 other path
  local header='^\[([a-z0-9][a-z0-9_-]*)\]$'
  local entry='^([a-zA-Z_][a-zA-Z0-9_]*)=(.*)$'
  [ -f "$config" ] && [ -r "$config" ] || die "找不到可读的配置：$config"
  while IFS= read -r line || [ -n "$line" ]; do
    line_no=$((line_no + 1))
    line=${line%$'\r'}
    # 允许 Windows 编辑器保存的 UTF-8 BOM。
    if [ "$line_no" -eq 1 ]; then line=${line#$'\xef\xbb\xbf'}; fi
    if [[ $line =~ ^[[:space:]]*(#.*)?$ ]]; then continue; fi
    if [[ $line =~ $header ]]; then
      name=${BASH_REMATCH[1]}
      for other in "${pool_names[@]}"; do
        if [ "$other" = "$name" ]; then
          die "$config:$line_no 重复的池名：$name"
        fi
      done
      index=$((index + 1))
      pool_names[index]=$name
      pool_paths[index]=''
    elif [ "$index" -ge 0 ] && [[ $line =~ $entry ]]; then
      key=${BASH_REMATCH[1]} value=${BASH_REMATCH[2]}
      for other in "${!entry_keys[@]}"; do
        if [[ ${entry_pools[other]} == "$name" && ${entry_keys[other]} == "$key" ]]; then
          die "$config:$line_no 池 $name 重复定义 $key"
        fi
      done
      entry_pools+=("$name") entry_keys+=("$key") entry_values+=("$value")
      if [ "$key" = path ]; then
        case "$value" in
          '') die "$config:$line_no 池 $name 的 path 为空" ;;
          /*|[a-zA-Z]:/*) pool_paths[index]=$value ;;
          *) pool_paths[index]="$repo/$value" ;;
        esac
      fi
    else
      die "$config:$line_no 应为 [池名] 或键=值"
    fi
  done < "$config"
  [ "$index" -ge 0 ] || die "配置没有定义池：$config"
  for index in "${!pool_names[@]}"; do
    path=${pool_paths[index]}
    [ -n "$path" ] || die "池 ${pool_names[index]} 缺少 path"
    for ((other=0; other<index; other++)); do
      if [[ $path == "${pool_paths[other]}" || $path -ef ${pool_paths[other]} ]]; then
        die "池 ${pool_names[other]} 和 ${pool_names[index]} 指向同一个目录"
      fi
    done
  done
}

select_pool() {
  local index
  pool=$1
  for index in "${!pool_names[@]}"; do
    if [ "${pool_names[index]}" = "$pool" ]; then
      pool_path=${pool_paths[index]}
      lease_file="$state_dir/$pool.lease"
      lock_file="$lease_file.lock"
      pending_record="$lease_file.pending"
      return
    fi
  done
  die "没有这个池：$pool（可选：${pool_names[*]}）"
}

inspect_pool() {
  local location common index
  pool_error=''
  if [[ $pool_path -ef $repo ]]; then
    pool_error='路径指向主工作区'
  elif [ ! -d "$pool_path" ]; then
    pool_error='目录不存在'
  elif ! location="$(git -C "$pool_path" rev-parse --is-inside-work-tree --show-prefix 2>/dev/null)" ||
       [ "$location" != true ]; then
    pool_error='路径不是 Git 工作区根'
  elif ! pool_path="$(cd -P -- "$pool_path" && pwd -P)" ||
       ! common="$(git -C "$pool_path" rev-parse --path-format=absolute --git-common-dir)"; then
    pool_error='无法解析池路径或 Git 公共目录'
  elif [[ ! $common -ef $repo_common ]]; then
    pool_kind=standalone
    return 0
  else
    for index in "${!worktrees[@]}"; do
      if [[ $pool_path -ef ${worktrees[index]} ]]; then
        pool_kind=linked
        pool_locked=${worktree_locked[index]}
        return 0
      fi
    done
    pool_error='同仓库工作区未登记在 git worktree list'
  fi
  return 1
}

dirty_status() {
  git -C "$pool_path" --no-optional-locks status --porcelain --untracked-files=all --ignore-submodules=none
}

head_label() {
  local commit
  git -C "$pool_path" symbolic-ref --quiet --short HEAD && return 0
  commit="$(git -C "$pool_path" rev-parse --short HEAD)" || return 1
  printf 'detached@%s\n' "$commit"
}

occupancy() {
  local record
  if [ -f "$lease_file" ]; then
    if record="$(cat -- "$lease_file")"; then
      record=${record//$'\r'/}
      printf '占用：%s\n' "${record//$'\n'/ }"
    else
      printf '租约刚变化或无法读取，请核对\n'
    fi
  elif [ -e "$lock_file" ]; then
    printf '有认领或释放操作占位\n'
  else
    printf '空闲\n'
  fi
}

show_pool() {
  local head status count kind purpose='' port='' index
  if ! inspect_pool; then
    printf '%s：%s（%s），%s\n' "$pool" "$pool_error" "$pool_path" "$(occupancy)"
    return 1
  fi
  head="$(head_label)" && status="$(dirty_status)" || die "$pool 无法读取 HEAD 或改动"
  count=0
  if [ -n "$status" ]; then count="$(printf '%s\n' "$status" | wc -l)"; fi
  case "$pool_kind" in
    linked) kind='主仓库 worktree' ;;
    standalone) kind='独立仓库，分支不与主仓库共享' ;;
  esac
  for index in "${!entry_keys[@]}"; do
    [ "${entry_pools[index]}" = "$pool" ] || continue
    case "${entry_keys[index]}" in
      purpose) purpose=${entry_values[index]} ;;
      PORT) port=${entry_values[index]} ;;
    esac
  done
  printf '%s %s 改动=%s %s %s\n' "$pool" "$head" "${count//[[:space:]]/}" "$kind" "$(occupancy)"
  printf '  路径=%s' "$pool_path"
  if [ -n "$purpose" ]; then printf ' 用途=%s' "$purpose"; fi
  if [ -n "$port" ]; then printf ' 配置端口=%s' "$port"; fi
  printf '\n'
}

setup_pools() {
  local name failed=0
  for name in "${pool_names[@]}"; do
    select_pool "$name"
    if ! inspect_pool; then
      printf '%s：%s（%s）\n' "$pool" "$pool_error" "$pool_path" >&2
      failed=1
    elif [ "$pool_kind" = standalone ]; then
      printf '%s：独立仓库，未在主仓库登记，分支不共享（%s）\n' "$pool" "$pool_path"
    elif [ "$pool_locked" = yes ]; then
      printf '%s：已登记，已锁定（%s）\n' "$pool" "$pool_path"
    elif git -C "$repo" worktree lock --reason "worktree-pool: $pool" -- "$pool_path"; then
      printf '%s：已登记，已加防 prune 锁（%s）\n' "$pool" "$pool_path"
    else
      printf '%s：无法加防 prune 锁（%s）\n' "$pool" "$pool_path" >&2
      failed=1
    fi
  done
  return "$failed"
}

begin_operation() {
  mkdir -p -- "$state_dir" || die "无法建立租约目录：$state_dir"
  # Bash 的 noclobber 重定向以排他方式创建文件，认领与释放共用它。
  if ! (set -o noclobber; : > "$lock_file") 2>/dev/null; then
    die "$pool 无法占位（可能正在认领或释放）：$lock_file"
  fi
  trap 'rm -f -- "$pending_record"; rm -- "$lock_file" || printf "wt_pool: 无法移除占位 %s\n" "$lock_file" >&2' EXIT
  trap 'exit 129' HUP
  trap 'exit 130' INT
  trap 'exit 143' TERM
}

run_hook() (
  local hook='' index key value
  export WT_POOL_NAME="$pool" WT_POOL_PATH="$pool_path" WT_POOL_REPO="$repo"
  for index in "${!entry_keys[@]}"; do
    [ "${entry_pools[index]}" = "$pool" ] || continue
    key=${entry_keys[index]} value=${entry_values[index]}
    export "WT_POOL_CFG_$key=$value"
    if [ "$key" = post_claim ]; then hook=$value; fi
  done
  if [ -n "$hook" ]; then
    cd -- "$pool_path" && bash -c "$hook"
  fi
)

lease_value() {
  local line prefix="$1="
  while IFS= read -r line || [ -n "$line" ]; do
    line=${line%$'\r'}
    if [[ $line == "$prefix"* ]]; then
      printf '%s\n' "${line#"$prefix"}"
      return 0
    fi
  done < "$lease_file"
  return 1
}

lease_matches() {
  local value
  value="$(lease_value "$1")" && [ "$value" = "$2" ]
}

claim_pool() {
  local lane=$1 branch=$2 start=${3-} status lease_id='' since resuming=no
  local before_ref before_commit after_ref after_commit after_status
  [[ -n $lane && $lane != *[$'\r\n']* ]] || die '路名不能为空或带换行'
  [[ -n $branch && $branch != *[$'\r\n']* ]] || die '分支不能为空或带换行'
  if [ "$branch" = - ] || [ "$#" -eq 3 ]; then
    [ -n "$start" ] || die '需要给出起点'
  fi
  begin_operation
  if [ -e "$lease_file" ] || [ -L "$lease_file" ]; then
    if [ -n "$start" ] || [ ! -f "$lease_file" ] ||
       ! lease_matches lane "$lane" || ! lease_matches branch "$branch"; then
      die "$pool $(occupancy)，请先由持有人释放，或换一个池"
    fi
    resuming=yes
    lease_id="$(lease_value lease)" || lease_id=''
  fi
  inspect_pool || die "$pool：$pool_error（$pool_path）"
  status="$(dirty_status)" || die "$pool 无法读取改动"
  [ -z "$status" ] || die "$pool 有未提交改动（含未跟踪文件），请先处理"
  if [ -n "$start" ]; then
    start="$(git -C "$repo" rev-parse --verify -q --end-of-options "$start^{commit}")" ||
      die "主仓库里解析不出起点 $3"
  fi
  before_ref="$(git -C "$pool_path" symbolic-ref --quiet HEAD)" || before_ref=''
  if [ "$resuming" = no ]; then
    before_commit="$(git -C "$pool_path" rev-parse --verify HEAD)" || die "$pool 无法读取起始提交"
    lease_id="$(od -An -N16 -tx1 /dev/urandom | tr -d '[:space:]')" || die '无法生成租约号'
    [ "${#lease_id}" -eq 32 ] || die '无法生成完整租约号'
    since="$(date -u '+%Y-%m-%dT%H:%M:%SZ')" || die '无法读取认领时间'
    # 先发布完整租约再切换。进程在切换或钩子中被杀时，池仍被占用。
    printf 'lane=%s\nbranch=%s\nsince=%s\nlease=%s\n' "$lane" "$branch" "$since" "$lease_id" > "$pending_record" &&
      mv -- "$pending_record" "$lease_file" || die "$pool 无法写入租约"
  fi

  local switch_args=()
  if [ "$branch" = - ]; then
    switch_args=(--detach "$start")
  elif [ -n "$start" ]; then
    switch_args=(-c "$branch" "$start")
  else
    switch_args=(--no-guess -- "$branch")
  fi
  if { [ "$resuming" = no ] || [ "$before_ref" != "refs/heads/$branch" ]; } &&
     ! git -C "$pool_path" switch -q "${switch_args[@]}"; then
    if [ "$resuming" = yes ]; then
      die "$pool 续用切换失败，保留原占用记录，请核对"
    fi
    after_ref="$(git -C "$pool_path" symbolic-ref --quiet HEAD)" || after_ref=''
    if after_commit="$(git -C "$pool_path" rev-parse --verify HEAD)" &&
       after_status="$(dirty_status)" &&
       [ "$before_ref" = "$after_ref" ] && [ "$before_commit" = "$after_commit" ] && [ -z "$after_status" ]; then
      rm -- "$lease_file" || die "$pool 切换失败，且无法移除租约 $lease_id"
      die "$pool 切换失败，未保留租约"
    fi
    die "$pool 切换失败且状态可能已变化，保留租约 $lease_id，请核对"
  fi
  local lease_label='旧记录，无租约号'
  if [ -n "$lease_id" ]; then lease_label="lease=$lease_id"; fi
  run_hook || die "$pool 认领后钩子失败，保留占用记录（$lease_label），请处理后再开工"
  printf '%s 路名=%s 分支=%s %s\n路径=%s\n' "$pool" "$lane" "$branch" "$lease_label" "$pool_path"
}

release_pool() {
  local flag=${1-} value=${2-}
  case "$flag:$#" in
    --force:1) ;;
    --lease:2|--lane:2) [ -n "$value" ] || die "$flag 需要非空值" ;;
    *) die '释放需要 --lease <号>、--lane <路名> 或 --force（选其一）' ;;
  esac
  begin_operation
  if [ "$flag" != --force ]; then
    [ -f "$lease_file" ] || die "$pool 没有占用记录"
    lease_matches "${flag#--}" "$value" || die "$pool 的 $flag 不匹配，拒绝释放"
  fi
  rm -f -- "$lease_file" || die "$pool 无法移除租约"
  printf '%s 已释放\n' "$pool"
}

config=''
if [ "${1-}" = --config ]; then
  [ -n "${2-}" ] || die '--config 需要路径'
  config=$2
  shift 2
fi
cmd=${1-list}
if [ "$#" -gt 0 ]; then shift; fi
case "$cmd" in
  -h|--help) usage; exit 0 ;;
  list|setup) [ "$#" -eq 0 ] || die "$cmd 不带参数" ;;
  claim) [ "$#" -eq 3 ] || [ "$#" -eq 4 ] || die '用法：claim <池> <路名> <分支|-> [<起点>]' ;;
  release) [ "$#" -ge 1 ] || die '用法：release <池> (--lease <号> | --lane <路名> | --force)' ;;
  *) die "未知命令：$cmd（list | setup | claim | release）" ;;
esac
read_worktrees
config=${config:-"$state_dir/pools.conf"}
read_config
case "$cmd" in
  list)
    failed=0
    for name in "${pool_names[@]}"; do
      select_pool "$name"
      show_pool || failed=1
    done
    exit "$failed" ;;
  setup) setup_pools ;;
  claim) select_pool "$1"; shift; claim_pool "$@" ;;
  release) select_pool "$1"; shift; release_pool "$@" ;;
esac

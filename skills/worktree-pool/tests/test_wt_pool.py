"""用真实 Git 仓库、常驻 worktree 和独立克隆验证认领、释放及配置。"""

from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import re
import shutil
import subprocess
from threading import Barrier
import time
from types import SimpleNamespace

import pytest


SKILL = Path(__file__).resolve().parents[1]
SCRIPT = SKILL / "scripts" / "wt_pool.sh"
UE_HOOK = SKILL / "references" / "ue-set-port.sh"


@pytest.fixture
def worktree_pool(tmp_path):
    bash, git_exe = shutil.which("bash"), shutil.which("git")
    if not bash or not git_exe:
        pytest.skip("需要 Bash 和 Git")

    repo = tmp_path / "主工作区 project"
    repo.mkdir()
    global_config = tmp_path / "git-global"
    global_config.write_text("", encoding="utf-8")
    env = {
        **os.environ,
        "GIT_CONFIG_GLOBAL": str(global_config),
        "GIT_CONFIG_NOSYSTEM": "1",
        "GIT_AUTHOR_NAME": "工作区池测试",
        "GIT_AUTHOR_EMAIL": "test@example.invalid",
        "GIT_COMMITTER_NAME": "工作区池测试",
        "GIT_COMMITTER_EMAIL": "test@example.invalid",
        "LC_ALL": "C",
    }

    def run(argv, *, cwd=repo, check=True):
        return subprocess.run(
            argv, cwd=cwd, env=env, capture_output=True, encoding="utf-8", check=check, timeout=30
        )

    def git(*args, cwd=repo, check=True):
        return run([git_exe, *args], cwd=cwd, check=check)

    def command(*args):
        return [bash, str(SCRIPT), *args]

    def pool(*args, cwd=repo, check=True):
        return run(command(*args), cwd=cwd, check=check)

    git("init", "-q", "-b", "main")
    (repo / "tracked.txt").write_text("原始内容\n", encoding="utf-8")
    (repo / ".gitignore").write_text(".claude/\nignored.txt\nSaved/\n", encoding="utf-8")
    git("add", ".")
    git("commit", "-qm", "初始提交")
    git("config", "status.showUntrackedFiles", "no")
    state = repo / ".claude" / "worktrees"
    path = state / "常驻 pool-a"
    git("worktree", "add", "-q", "--detach", str(path), "HEAD")
    config = state / "pools.conf"
    config.write_text("[pool-a]\npath=.claude/worktrees/常驻 pool-a\npurpose=实现\n", encoding="utf-8")
    lease = state / "pool-a.lease"
    return SimpleNamespace(
        repo=repo, path=path, state=state, config=config, lease=lease,
        lock=state / "pool-a.lease.lock", git=git, pool=pool, run=run, command=command, env=env, bash=bash,
    )


def lease_number(result):
    match = re.search(r"\blease=([0-9a-f]{32})\b", result.stdout)
    assert match, (result.stdout, result.stderr)
    return match.group(1)


def test_two_concurrent_claims_only_one_succeeds(worktree_pool):
    wt = worktree_pool
    with wt.config.open("a", encoding="utf-8") as config:
        config.write("post_claim=sleep 1\n")
    start = Barrier(2)

    def claim(branch):
        start.wait(timeout=5)
        return wt.pool("claim", "pool-a", "同一路名", branch, "main", check=False)

    branches = ["feat/one", "feat/two"]
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(claim, branches))
    assert sorted(result.returncode for result in results) == [0, 1], results
    winner, loser = sorted(zip(results, branches), key=lambda pair: pair[0].returncode)
    result, branch = winner
    other_result, other_branch = loser
    assert "无法占位" in other_result.stderr or "占用" in other_result.stderr
    assert wt.git("branch", "--show-current", cwd=wt.path).stdout.strip() == branch
    assert wt.git("branch", "--list", other_branch).stdout == ""
    assert f"lease={lease_number(result)}" in wt.lease.read_text(encoding="utf-8")
    assert not wt.lock.exists()


def test_release_requires_matching_lease_and_keeps_branch(worktree_pool):
    wt = worktree_pool
    branch = "feat/first"
    lease = lease_number(wt.pool("claim", "pool-a", "泳道一", branch, "main"))
    original = wt.lease.read_bytes()
    for args in ((), ("--lease", "wrong"), ("--lane", "另一道")):
        result = wt.pool("release", "pool-a", *args, check=False)
        assert result.returncode != 0
        assert wt.lease.read_bytes() == original
    wt.pool("release", "pool-a", "--lease", lease)
    assert not wt.lease.exists()
    assert wt.git("branch", "--show-current", cwd=wt.path).stdout.strip() == branch
    assert wt.git("rev-parse", branch).stdout == wt.git("rev-parse", "main").stdout

    next_lease = lease_number(wt.pool("claim", "pool-a", "泳道一", branch))
    assert next_lease != lease
    assert wt.pool("release", "pool-a", "--lease", lease, check=False).returncode != 0
    wt.pool("release", "pool-a", "--force")
    assert not wt.lease.exists()


def test_resume_keeps_lease_and_reruns_hook_without_switching_current_branch(worktree_pool):
    wt = worktree_pool
    with wt.config.open("a", encoding="utf-8") as config:
        config.write('post_claim=git branch --show-current >> ignored.txt\n')
    lease = lease_number(wt.pool("claim", "pool-a", "lane", "feat/resume", "main"))
    original = wt.lease.read_bytes()
    # 在原分支上续用时只跑池钩子。重新 git switch 会触发这个 Git 钩子并失败。
    checkout_hook = wt.repo / ".git" / "hooks" / "post-checkout"
    checkout_hook.write_bytes(b"#!/bin/sh\nexit 1\n")
    checkout_hook.chmod(0o755)

    resumed = wt.pool("claim", "pool-a", "lane", "feat/resume")
    assert lease_number(resumed) == lease
    assert wt.lease.read_bytes() == original
    assert (wt.path / "ignored.txt").read_text(encoding="utf-8").splitlines() == ["feat/resume", "feat/resume"]
    assert not wt.lock.exists()
    wt.pool("release", "pool-a", "--lease", lease)


@pytest.mark.parametrize("newline", [b"\n", b"\r\n"])
def test_legacy_lease_can_resume_and_releases_by_exact_lane(worktree_pool, newline):
    wt = worktree_pool
    wt.git("branch", "feat/old", "main")
    original = newline.join([b"lane=old.*", b"branch=feat/old", b"since=2026-10-21T12:00"])
    wt.lease.write_bytes(original)
    listed = wt.pool("list").stdout
    assert "占用" in listed and "lane=old.*" in listed
    assert wt.pool("claim", "pool-a", "old.*", "feat/new", "main", check=False).returncode != 0
    resumed = wt.pool("claim", "pool-a", "old.*", "feat/old")
    assert "旧记录，无租约号" in resumed.stdout
    assert "lease=" not in resumed.stdout
    assert wt.git("branch", "--show-current", cwd=wt.path).stdout.strip() == "feat/old"
    assert wt.lease.read_bytes() == original
    assert wt.pool("release", "pool-a", "--lane", "old-x", check=False).returncode != 0
    assert wt.pool("release", "pool-a", "--lease", "anything", check=False).returncode != 0
    wt.pool("release", "pool-a", "--lane", "old.*")
    assert not wt.lease.exists()


@pytest.mark.parametrize(
    "args",
    [
        ("lane", "feat/other"),
        ("another-lane", "feat/held"),
        ("lane", "feat/held", "main"),
        ("lane", "-", "main"),
    ],
    ids=["分支不同", "路名不同", "带起点", "分离头指针"],
)
def test_occupied_pool_rejects_claim_that_is_not_a_resume(worktree_pool, args):
    wt = worktree_pool
    wt.git("branch", "feat/other", "main")
    wt.pool("claim", "pool-a", "lane", "feat/held", "main")
    original = wt.lease.read_bytes()

    result = wt.pool("claim", "pool-a", *args, check=False)
    assert result.returncode != 0 and "请先由持有人释放" in result.stderr
    assert wt.lease.read_bytes() == original
    assert wt.git("branch", "--show-current", cwd=wt.path).stdout.strip() == "feat/held"
    assert not wt.lock.exists()


def test_resume_rejects_untracked_files_and_keeps_record(worktree_pool):
    wt = worktree_pool
    wt.pool("claim", "pool-a", "lane", "feat/held", "main")
    original = wt.lease.read_bytes()
    (wt.path / "untracked.txt").touch()

    result = wt.pool("claim", "pool-a", "lane", "feat/held", check=False)
    assert result.returncode != 0 and "含未跟踪文件" in result.stderr
    assert wt.lease.read_bytes() == original
    assert not wt.lock.exists()


def test_resume_switch_failure_keeps_original_lease(worktree_pool):
    wt = worktree_pool
    wt.pool("claim", "pool-a", "lane", "feat/held", "main")
    original = wt.lease.read_bytes()
    checkout_hook = wt.repo / ".git" / "hooks" / "post-checkout"
    wt.git("switch", "--detach", cwd=wt.path)
    checkout_hook.write_bytes(b"#!/bin/sh\nexit 1\n")
    checkout_hook.chmod(0o755)

    result = wt.pool("claim", "pool-a", "lane", "feat/held", check=False)
    assert result.returncode != 0 and "保留原占用记录" in result.stderr
    assert wt.git("branch", "--show-current", cwd=wt.path).stdout.strip() == "feat/held"
    assert wt.lease.read_bytes() == original
    assert not wt.lock.exists()


def test_remote_only_branch_needs_explicit_start(worktree_pool):
    wt = worktree_pool
    wt.git("config", "remote.origin.fetch", "+refs/heads/*:refs/remotes/origin/*")
    wt.git("update-ref", "refs/remotes/origin/feat/remote-only", "main")

    result = wt.pool("claim", "pool-a", "lane", "feat/remote-only", check=False)
    assert result.returncode != 0
    assert not wt.lease.exists()
    wt.pool("claim", "pool-a", "lane", "feat/remote-only", "origin/feat/remote-only")
    assert wt.git("branch", "--show-current", cwd=wt.path).stdout.strip() == "feat/remote-only"
    assert wt.git("rev-parse", "feat/remote-only").stdout == wt.git("rev-parse", "origin/feat/remote-only").stdout


def test_status_checks_tracked_and_untracked_even_if_user_config_hides_them(worktree_pool):
    wt = worktree_pool
    (wt.path / "ignored.txt").touch()
    untracked = wt.path / "untracked.txt"
    untracked.touch()
    (wt.path / "tracked.txt").write_text("已改动\n", encoding="utf-8")
    wt.git("add", "tracked.txt", cwd=wt.path)
    assert "改动=2" in wt.pool("list").stdout
    result = wt.pool("claim", "pool-a", "lane", "feat/a", "main", check=False)
    assert result.returncode != 0
    assert "含未跟踪文件" in result.stderr
    assert not wt.lease.exists()
    assert not wt.lock.exists()

    wt.git("restore", "--staged", "--worktree", "tracked.txt", cwd=wt.path)
    assert "改动=1" in wt.pool("list").stdout
    assert wt.pool("claim", "pool-a", "lane", "feat/a", "main", check=False).returncode != 0
    untracked.unlink()
    assert "改动=0" in wt.pool().stdout
    wt.pool("claim", "pool-a", "lane", "feat/a", "main")
    assert (wt.path / "ignored.txt").is_file()


def test_hook_receives_only_pool_values_and_runs_in_pool(worktree_pool):
    wt = worktree_pool
    with wt.config.open("a", encoding="utf-8") as config:
        config.write(
            "PORT=31001\nLABEL=词 = 原样 $WT_POOL_NAME\n"
            'post_claim=printf "%s\\n" "$WT_POOL_NAME" "$WT_POOL_PATH" "$WT_POOL_REPO" '
            '"$WT_POOL_CFG_PORT" "$WT_POOL_CFG_LABEL" "$WT_POOL_CFG_purpose" "${WT_POOL_CFG_OTHER-unset}" '
            '"$(git branch --show-current)" "$PWD" > hook-result\n'
            "[pool-b]\npath=../另一份\npurpose=别的池\nOTHER=other\n"
        )
    wt.pool("claim", "pool-a", "lane", "feat/hook", "main")
    name, pool_path, repo_path, port, label, purpose, other, branch, cwd = (
        (wt.path / "hook-result").read_text(encoding="utf-8").splitlines()
    )
    assert (name, port, label, purpose, other, branch) == (
        "pool-a", "31001", "词 = 原样 $WT_POOL_NAME", "实现", "unset", "feat/hook"
    )
    assert pool_path == cwd
    assert wt.run([wt.bash, "-c", '[[ "$1" -ef "$2" ]]', "-", pool_path, str(wt.path)]).returncode == 0
    assert wt.run([wt.bash, "-c", '[[ "$1" -ef "$2" ]]', "-", repo_path, str(wt.repo)]).returncode == 0


def test_resume_and_force_release_cannot_proceed_while_hook_is_running(worktree_pool):
    wt = worktree_pool
    ready = wt.path / "hook-ready"
    finish = wt.path / "hook-finish"
    with wt.config.open("a", encoding="utf-8") as config:
        config.write("post_claim=touch hook-ready; while [ ! -f hook-finish ]; do sleep 0.05; done\n")
    with subprocess.Popen(
        wt.command("claim", "pool-a", "lane", "feat/held", "main"),
        cwd=wt.repo, env=wt.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, encoding="utf-8",
    ) as owner:
        try:
            deadline = time.monotonic() + 15
            while not ready.is_file() and owner.poll() is None and time.monotonic() < deadline:
                time.sleep(0.05)
            assert ready.is_file()
            result = wt.pool("claim", "pool-a", "lane", "feat/held", check=False)
            assert result.returncode != 0 and "无法占位" in result.stderr
            result = wt.pool("release", "pool-a", "--force", check=False)
            assert result.returncode != 0 and "无法占位" in result.stderr
            assert wt.lease.is_file()
        finally:
            finish.touch()
            stdout, stderr = owner.communicate(timeout=30)
        assert owner.returncode == 0, (stdout, stderr)
    wt.pool("release", "pool-a", "--force")
    assert not wt.lease.exists()


def test_failed_hook_preserves_lease_and_reports_failure(worktree_pool):
    wt = worktree_pool
    with wt.config.open("a", encoding="utf-8") as config:
        config.write("post_claim=exit 7\n")
    result = wt.pool("claim", "pool-a", "lane", "feat/hook-failed", "main", check=False)
    assert result.returncode != 0
    record = dict(line.split("=", 1) for line in wt.lease.read_text(encoding="utf-8").splitlines())
    lease = record["lease"]
    assert result.stdout == "" and re.fullmatch("[0-9a-f]{32}", lease)
    assert lease in result.stderr and "钩子失败" in result.stderr
    assert "占用" in wt.pool("list").stdout
    assert not wt.lock.exists()
    wt.pool("release", "pool-a", "--lease", lease)


def test_rejected_switch_clears_lease_without_changing_head(worktree_pool):
    wt = worktree_pool
    result = wt.pool("claim", "pool-a", "lane", "no-such-branch", check=False)
    assert result.returncode != 0
    assert "未保留租约" in result.stderr
    assert wt.git("branch", "--show-current", cwd=wt.path).stdout == ""
    assert not wt.lease.exists()
    assert not wt.lock.exists()
    wt.pool("claim", "pool-a", "lane", "feat/retry", "main")


def test_git_hook_failure_after_switch_leaves_lease(worktree_pool):
    wt = worktree_pool
    hook = wt.repo / ".git" / "hooks" / "post-checkout"
    hook.write_bytes(b"#!/bin/sh\nexit 1\n")
    hook.chmod(0o755)
    result = wt.pool("claim", "pool-a", "lane", "feat/switched", "main", check=False)
    assert result.returncode != 0 and "保留租约" in result.stderr
    assert wt.git("branch", "--show-current", cwd=wt.path).stdout.strip() == "feat/switched"
    assert wt.lease.is_file()
    assert not wt.lock.exists()
    wt.pool("release", "pool-a", "--lane", "lane")


def test_missing_default_and_explicit_config_fail(worktree_pool):
    wt = worktree_pool
    wt.config.unlink()
    for opts in ((), ("--config", "other.conf")):
        result = wt.pool(*opts, "list", check=False)
        assert result.returncode != 0
        assert "找不到可读的配置" in result.stderr
    assert not wt.lease.exists()


def test_config_override_from_linked_worktree_has_same_lease_location(worktree_pool):
    wt = worktree_pool
    wt.config.unlink()
    # 认领时不能把临时配置自己算成未跟踪文件。
    other_config = wt.path / "Saved" / "配置.conf"
    other_config.parent.mkdir()
    other_config.write_bytes(f"[pool-a]\r\npath={wt.path.as_posix()}\r\npurpose=新用途".encode("utf-8-sig"))
    opts = ("--config", "Saved/配置.conf")
    assert "用途=新用途" in wt.pool(*opts, "list", cwd=wt.path).stdout
    lease = lease_number(wt.pool(*opts, "claim", "pool-a", "lane", "feat/override", "main", cwd=wt.path))
    assert f"lease={lease}" in wt.lease.read_text(encoding="utf-8")
    wt.pool("--config", str(other_config), "release", "pool-a", "--lease", lease)


def test_setup_locks_registered_worktree_and_marks_independent_baseline(worktree_pool):
    wt = worktree_pool
    baseline = wt.state / "pool-base"
    wt.git("clone", "-q", "--shared", str(wt.repo), str(baseline))
    with wt.config.open("a", encoding="utf-8") as config:
        config.write("[pool-base]\npath=.claude/worktrees/pool-base\npurpose=基线\n")
    result = wt.pool("setup")
    assert "pool-a：已登记，已加防 prune 锁" in result.stdout
    assert "pool-base：独立仓库，未在主仓库登记" in result.stdout
    assert "locked worktree-pool: pool-a" in wt.git("worktree", "list", "--porcelain").stdout
    assert "pool-a：已登记，已锁定" in wt.pool("setup").stdout
    assert "独立仓库" in wt.pool("list").stdout

    wt.git("commit", "-qm", "只在主仓库推进 main", "--allow-empty")
    wt.pool("claim", "pool-base", "基线", "-", "main")
    assert wt.git("rev-parse", "HEAD", cwd=baseline).stdout == wt.git("rev-parse", "main").stdout
    assert wt.git("branch", "--show-current", cwd=baseline).stdout == ""
    wt.pool("release", "pool-base", "--lane", "基线")


def test_setup_rejects_missing_path_and_claim_rejects_main_subdirectory(worktree_pool):
    wt = worktree_pool
    (wt.repo / "nested").mkdir()
    with wt.config.open("a", encoding="utf-8") as config:
        config.write("[pool-missing]\npath=missing\n[pool-nested]\npath=nested\n")
    result = wt.pool("setup", check=False)
    assert result.returncode != 0
    assert "pool-missing：目录不存在" in result.stderr
    assert "pool-nested：路径不是 Git 工作区根" in result.stderr
    result = wt.pool("claim", "pool-nested", "lane", "feat/wrong-tree", "main", check=False)
    assert result.returncode != 0
    assert wt.git("branch", "--show-current").stdout.strip() == "main"
    assert not (wt.state / "pool-nested.lease").exists()


@pytest.mark.parametrize(
    "before, after",
    [
        (None, b"\r\n[/Script/UnrealEd.LevelEditorPlaySettings]\r\nServerPort=31001\r\n"),
        (b"[/Script/UnrealEd.LevelEditorPlaySettings]\r\nPlayNumberOfClients=2\r\n",
         b"[/Script/UnrealEd.LevelEditorPlaySettings]\r\nServerPort=31001\r\nPlayNumberOfClients=2\r\n"),
        (b"[/Script/UnrealEd.LevelEditorPlaySettings]\r\nServerPort=31000\r\nOther=1\r\n",
         b"[/Script/UnrealEd.LevelEditorPlaySettings]\r\nServerPort=31001\r\nOther=1\r\n"),
    ],
    ids=["文件缺失", "补字段", "改端口"],
)
def test_ue_hook_preserves_crlf(worktree_pool, before, after):
    wt = worktree_pool
    if wt.run([wt.bash, "-c", "sed --version"], check=False).returncode != 0:
        pytest.skip("UE 示例钩子需要 GNU sed")
    shutil.copyfile(UE_HOOK, wt.state / "ue-set-port.sh")
    with wt.config.open("a", encoding="utf-8") as config:
        config.write('PORT=31001\npost_claim=bash "$WT_POOL_REPO/.claude/worktrees/ue-set-port.sh"\n')
    ini = wt.path / "Saved" / "Config" / "WindowsEditor" / "EditorPerProjectUserSettings.ini"
    if before is not None:
        ini.parent.mkdir(parents=True)
        ini.write_bytes(before)
    wt.pool("claim", "pool-a", "lane", "feat/ue", "main")
    assert ini.read_bytes() == after

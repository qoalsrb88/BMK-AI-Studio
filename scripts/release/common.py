"""릴리스 검증·패키징·게시 스크립트 공용 유틸리티."""
from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
from pathlib import Path


def ensure_utf8_stdio() -> None:
    """영문 Windows(cp1252) 콘솔에서도 한글 CLI 출력이 깨지거나 예외가 나지 않도록 UTF-8로 재설정합니다."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, 'reconfigure', None)
        if callable(reconfigure):
            try:
                reconfigure(encoding='utf-8', errors='replace')
            except (OSError, ValueError):
                pass


ensure_utf8_stdio()

REPO_ROOT = Path(__file__).resolve().parents[2]
DEFAULT_REPO = 'qoalsrb88/BMK-AI-Studio'
VERSION_RE = re.compile(r'^[0-9]+\.[0-9]+\.[0-9]+(?:[-.][0-9A-Za-z]+)*$')
COMMIT_RE = re.compile(r'^[0-9a-f]{40}$')
REPO_RE = re.compile(r'^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$')
FLAVORS = ('CPU', 'NVIDIA')


def normalize_version(version: str) -> str:
    """선행 'v'를 제거하고 안전한 버전 문자열인지 검증합니다."""
    cleaned = version.strip().lstrip('vV')
    if not VERSION_RE.fullmatch(cleaned):
        raise ValueError(f'유효하지 않은 버전 형식입니다: {version!r}')
    return cleaned


def normalize_repo(repo: str) -> str:
    """owner/name 형식의 GitHub 저장소 식별자를 검증합니다."""
    cleaned = repo.strip()
    if not REPO_RE.fullmatch(cleaned):
        raise ValueError(f'유효하지 않은 GitHub 저장소 형식입니다: {repo!r}')
    return cleaned


def normalize_flavor(flavor: str) -> str:
    """CPU 또는 NVIDIA 배포 구분을 정규화합니다."""
    upper = flavor.strip().upper()
    if upper not in FLAVORS:
        raise ValueError(f'지원하지 않는 배포 구분입니다: {flavor!r} (CPU 또는 NVIDIA)')
    return upper


def release_paths(version: str, root: Path = REPO_ROOT) -> dict[str, Path]:
    """버전별 표준 릴리스·검증·포터블 경로를 계산합니다."""
    ver = normalize_version(version)
    base = Path(root).resolve()
    return {
        'root': base,
        'version': ver,
        'tag': f'v{ver}',
        'release_dir': base / f'release-{ver}',
        'evidence_dir': base / f'validation-{ver}',
        'portable_root': base / 'portable',
    }


def flavor_paths(version: str, flavor: str, root: Path = REPO_ROOT) -> dict[str, Path]:
    """CPU/NVIDIA별 패키지·ZIP·포터블·증거 경로를 계산합니다."""
    info = release_paths(version, root)
    ver = info['version']
    fl = normalize_flavor(flavor)
    base = info['root']
    return {
        **info,
        'flavor': fl,
        'bundle_dir': base / f'package-{ver}-{fl.lower()}' / 'BMK-AI-Studio',
        'archive_path': info['release_dir'] / f'BMK-AI-Studio-{ver}-Windows-x64-{fl}.zip',
        'portable_dir': info['portable_root'] / f'BMK-AI-Studio-{ver}-{fl}',
        'flavor_evidence': info['evidence_dir'] / fl,
    }


def sha256_file(path: Path) -> str:
    """파일의 SHA256 16진 해시를 계산합니다."""
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def read_commit(evidence_dir: Path, commit: str | None = None) -> str:
    """명시 커밋 또는 validation-<버전>/commit.txt에서 40자 커밋 SHA를 읽습니다."""
    value = (commit or '').strip()
    if not value:
        commit_file = Path(evidence_dir) / 'commit.txt'
        if not commit_file.is_file():
            raise FileNotFoundError(f'커밋 파일이 없습니다: {commit_file}')
        value = commit_file.read_text(encoding='utf-8').strip()
    if not COMMIT_RE.fullmatch(value):
        raise ValueError(f'유효한 40자 커밋 SHA가 아닙니다: {value!r}')
    return value


def git_head(root: Path = REPO_ROOT) -> str:
    """저장소의 현재 HEAD 커밋 SHA를 반환합니다."""
    return subprocess.check_output(['git', 'rev-parse', 'HEAD'], cwd=root, text=True).strip()


def git_is_clean(root: Path = REPO_ROOT) -> bool:
    """저장소 작업 트리에 추적/미추적 변경이 없는지 확인합니다."""
    return not subprocess.check_output(['git', 'status', '--porcelain'], cwd=root, text=True).strip()


def github_token_from_git(repo: str = DEFAULT_REPO, root: Path = REPO_ROOT) -> str:
    """비대화형 git credential fill로 GitHub 토큰을 메모리에서만 조회합니다."""
    repo = normalize_repo(repo)
    env = os.environ.copy()
    env.update(GIT_TERMINAL_PROMPT='0', GCM_INTERACTIVE='never')
    result = subprocess.run(
        ['git', '-c', 'credential.interactive=never', 'credential', 'fill'],
        input=f'protocol=https\nhost=github.com\npath={repo}.git\n\n',
        cwd=root,
        env=env,
        text=True,
        capture_output=True,
        check=True,
    )
    fields = dict(line.split('=', 1) for line in result.stdout.splitlines() if '=' in line)
    token = fields.get('password', '').strip()
    if not token:
        raise RuntimeError('GitHub 자격 증명을 가져올 수 없습니다.')
    return token


def github_token_from_gh(root: Path = REPO_ROOT) -> str:
    """gh CLI에서 현재 로그인 토큰을 메모리에서만 조회합니다."""
    token = subprocess.check_output(['gh', 'auth', 'token'], cwd=root, text=True).strip()
    if not token:
        raise RuntimeError('gh 인증 토큰을 가져올 수 없습니다.')
    return token


def github_headers(
    repo: str = DEFAULT_REPO,
    user_agent: str = 'BMK-release-validation',
    prefer_gh: bool = False,
    root: Path = REPO_ROOT,
) -> dict[str, str]:
    """메모리 내 토큰으로 GitHub API 요청 헤더를 구성합니다."""
    token = None
    if prefer_gh:
        try:
            token = github_token_from_gh(root)
        except (OSError, subprocess.SubprocessError, RuntimeError):
            token = None
    if not token:
        token = github_token_from_git(repo, root)
    return {
        'Authorization': 'Bearer ' + token,
        'Accept': 'application/vnd.github+json',
        'X-GitHub-Api-Version': '2026-03-10',
        'User-Agent': user_agent,
    }

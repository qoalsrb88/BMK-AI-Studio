"""기존 GitHub Release 자산 스냅샷 및 대상 커밋의 Windows CI 실행 결과 수집."""
from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from release.common import (  # noqa: E402
    DEFAULT_REPO,
    REPO_ROOT,
    github_headers,
    normalize_repo,
    read_commit,
    release_paths,
)


def api_get(repo: str, path: str, headers: dict[str, str]):
    url = f'https://api.github.com/repos/{normalize_repo(repo)}{path}'
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def snapshot_previous_releases(version: str, repo: str = DEFAULT_REPO, root: Path = REPO_ROOT, headers: dict[str, str] | None = None) -> list[dict]:
    """게시 전 기존 Release 자산 목록과 해시를 previous-releases.json에 보존합니다."""
    info = release_paths(version, root)
    info['evidence_dir'].mkdir(parents=True, exist_ok=True)
    req_headers = headers or github_headers(repo=repo, prefer_gh=True, root=root)
    all_releases = api_get(repo, '/releases?per_page=100', req_headers)
    if any(r['tag_name'] == info['tag'] for r in all_releases):
        raise RuntimeError(f'{info["tag"]} 릴리스가 이미 존재합니다.')
    # 비로그인 verify_public은 공개된 릴리스만 조회할 수 있으므로 draft 릴리스는 스냅샷에서 제외합니다.
    releases = [
        {
            'id': r['id'],
            'tag_name': r['tag_name'],
            'assets': [{key: a.get(key) for key in ('id', 'name', 'size', 'digest')} for a in r['assets']],
        }
        for r in all_releases
        if not r.get('draft')
    ]
    target = info['evidence_dir'] / 'previous-releases.json'
    with target.open('x', encoding='utf-8') as stream:
        json.dump(releases, stream, indent=2)
    print(json.dumps([(r['tag_name'], len(r['assets'])) for r in releases]))
    return releases


def snapshot_ci_run(
    version: str,
    repo: str = DEFAULT_REPO,
    commit: str | None = None,
    workflow_suffix: str = 'windows-tests.yml',
    root: Path = REPO_ROOT,
    headers: dict[str, str] | None = None,
) -> dict | None:
    """대상 커밋의 Windows 테스트 CI 실행 상태를 조회해 성공 시 ci.json에 기록합니다."""
    info = release_paths(version, root)
    info['evidence_dir'].mkdir(parents=True, exist_ok=True)
    sha = read_commit(info['evidence_dir'], commit)
    req_headers = headers or github_headers(repo=repo, prefer_gh=True, root=root)
    runs = [
        r
        for r in api_get(repo, f'/actions/runs?head_sha={sha}', req_headers).get('workflow_runs', [])
        if r.get('path', '').endswith(workflow_suffix)
    ]
    status = [{'id': r['id'], 'status': r['status'], 'conclusion': r['conclusion'], 'html_url': r['html_url']} for r in runs]
    print(json.dumps(status, indent=2))
    done = [r for r in runs if r['status'] == 'completed']
    if not done:
        return None
    run = done[0]
    if run.get('conclusion') != 'success':
        raise RuntimeError(f'Windows CI 실행이 성공하지 않았습니다: {run.get("conclusion")}')
    record = {
        'id': run['id'],
        'head_sha': run['head_sha'],
        'status': run['status'],
        'conclusion': run['conclusion'],
        'html_url': run['html_url'],
    }
    (info['evidence_dir'] / 'ci.json').write_text(json.dumps(record, indent=2), encoding='utf-8')
    print('ci.json written')
    return record


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True, help='릴리스 버전 (예: 0.9.19)')
    parser.add_argument('--mode', required=True, choices=['previous', 'ci'], help='수집 대상')
    parser.add_argument('--repo', default=DEFAULT_REPO, help='GitHub 저장소 (owner/name)')
    parser.add_argument('--commit', help='대상 40자 커밋 SHA (생략 시 validation-<버전>/commit.txt)')
    parser.add_argument('--root', type=Path, default=REPO_ROOT, help='저장소 루트 경로')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.mode == 'previous':
        snapshot_previous_releases(args.version, repo=args.repo, root=args.root)
    else:
        snapshot_ci_run(args.version, repo=args.repo, commit=args.commit, root=args.root)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

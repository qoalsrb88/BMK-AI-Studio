"""GitHub Release 초안 생성·자산 업로드·SHA256 검증·게시(자격 증명은 메모리만 사용, 기존 자산 덮어쓰기 금지)."""
from __future__ import annotations

import argparse
import http.client
import json
import sys
import urllib.parse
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
    release_paths,
    sha256_file,
)


class ProgressFile:
    """대용량 릴리스 자산 업로드 진행률을 10% 단위로 출력하는 스트림 래퍼."""

    def __init__(self, path: Path):
        self.path = Path(path)
        self.total = max(1, self.path.stat().st_size)
        self.stream = self.path.open('rb')
        self.sent = 0
        self.step = 0

    def read(self, size: int = -1) -> bytes:
        chunk = self.stream.read(size)
        self.sent += len(chunk)
        step = int(self.sent * 10 / self.total)
        if step > self.step:
            self.step = step
            print(f'{self.path.name}: {min(step * 10, 100)}% sent', flush=True)
        return chunk

    def close(self) -> None:
        self.stream.close()


def _api(repo: str, headers: dict[str, str], path: str, method: str = 'GET', payload=None):
    api_base = f'https://api.github.com/repos/{normalize_repo(repo)}'
    data = json.dumps(payload).encode() if payload is not None else None
    req_headers = dict(headers)
    if data is not None:
        req_headers['Content-Type'] = 'application/json'
    request = urllib.request.Request(api_base + path, data=data, headers=req_headers, method=method)
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def _find_release(repo: str, headers: dict[str, str], tag: str):
    matches = [r for r in _api(repo, headers, '/releases?per_page=100') if r['tag_name'] == tag]
    if len(matches) > 1:
        raise RuntimeError(f'동일 태그 릴리스가 중복 존재합니다: {tag}')
    return matches[0] if matches else None


def run_release(
    version: str,
    mode: str,
    *,
    title: str | None = None,
    repo: str = DEFAULT_REPO,
    root: Path = REPO_ROOT,
    headers: dict[str, str] | None = None,
) -> dict:
    """지정 모드로 GitHub Release 초안 생성, 자산 업로드, 해시 검증 또는 게시를 수행합니다."""
    info = release_paths(version, root)
    ver = info['version']
    tag = info['tag']
    folder = info['release_dir']
    evidence = info['evidence_dir']
    repo = normalize_repo(repo)

    report = json.loads((folder / 'RELEASE_VALIDATION.json').read_text(encoding='utf-8'))
    if report.get('passed') is not True or report.get('version') != ver:
        raise RuntimeError(f'RELEASE_VALIDATION.json이 {ver} 통과 상태가 아닙니다.')
    commit = report['source_commit']

    req_headers = headers or github_headers(repo=repo, root=root)
    release = _find_release(repo, req_headers, tag)

    if mode == 'create':
        if release:
            raise RuntimeError(f'릴리스가 이미 존재합니다({tag}); 먼저 상태를 확인하세요.')
        notes = (evidence / 'release-notes.md').read_text(encoding='utf-8')
        release_title = (title or f'BMK AI Studio {ver} 베타').strip()
        release = _api(
            repo,
            req_headers,
            '/releases',
            'POST',
            {
                'tag_name': tag,
                'target_commitish': commit,
                'name': release_title,
                'body': notes,
                'draft': True,
                'prerelease': True,
                'generate_release_notes': False,
                'make_latest': 'false',
            },
        )
        summary = {'id': release['id'], 'tag': release['tag_name'], 'draft': release['draft']}
        print(json.dumps(summary, ensure_ascii=False))
        return summary

    if mode not in ('upload', 'verify', 'publish'):
        raise ValueError(f'알 수 없는 릴리스 작업입니다: {mode!r}')

    if not release or release.get('target_commitish') != commit:
        raise RuntimeError(f'대상 릴리스({tag})가 없거나 커밋({commit})이 일치하지 않습니다.')

    index = json.loads((evidence / 'asset-index.json').read_text(encoding='utf-8'))
    if mode == 'upload':
        if not release.get('draft'):
            raise RuntimeError('이미 게시된 릴리스 자산은 수정하지 않습니다.')
        existing = {a['name']: a for a in release['assets']}
        for item in index:
            path = folder / item['name']
            if not path.is_file() or path.stat().st_size != item['size'] or sha256_file(path) != item['sha256']:
                raise RuntimeError(f'로컬 자산 해시/크기 불일치: {path.name}')
            if path.name in existing:
                asset = existing[path.name]
                if asset['size'] != item['size'] or asset.get('digest') != 'sha256:' + item['sha256']:
                    raise RuntimeError(f'원격 기존 자산 해시 불일치: {path.name}')
                print(path.name + ': existing verified asset', flush=True)
                continue
            route = f'/repos/{repo}/releases/{release["id"]}/assets?name=' + urllib.parse.quote(path.name)
            upload_headers = dict(
                req_headers,
                **{'Content-Type': 'application/octet-stream', 'Content-Length': str(item['size'])},
            )
            body = ProgressFile(path)
            connection = http.client.HTTPSConnection('uploads.github.com', timeout=900, blocksize=1024 * 1024)
            try:
                connection.request('POST', route, body=body, headers=upload_headers)
                response = connection.getresponse()
                payload = response.read()
                if response.status != 201:
                    raise RuntimeError(f'업로드 실패 HTTP {response.status} ({path.name})')
                asset = json.loads(payload)
                if asset['size'] != item['size'] or asset.get('digest') != 'sha256:' + item['sha256']:
                    raise RuntimeError(f'업로드 후 GitHub SHA256 불일치: {path.name}')
                print(path.name + ': GitHub SHA256 verified', flush=True)
            finally:
                body.close()
                connection.close()

    release = _api(repo, req_headers, f'/releases/{release["id"]}')
    actual = {a['name']: a for a in release['assets']}
    if set(actual) != {x['name'] for x in index}:
        raise RuntimeError('릴리스 자산 집합이 asset-index.json과 일치하지 않습니다.')
    for item in index:
        asset = actual[item['name']]
        if (
            asset.get('state') != 'uploaded'
            or asset.get('size') != item['size']
            or asset.get('digest') != 'sha256:' + item['sha256']
        ):
            raise RuntimeError(f'원격 자산 검증 실패: {item["name"]}')

    if mode == 'publish':
        if not release.get('draft'):
            raise RuntimeError('릴리스가 이미 게시되어 있습니다.')
        release = _api(
            repo,
            req_headers,
            f'/releases/{release["id"]}',
            'PATCH',
            {'draft': False, 'prerelease': True, 'make_latest': 'false'},
        )
        if release.get('draft') is not False:
            raise RuntimeError('릴리스 게시 상태 전환을 확인하지 못했습니다.')

    summary = {
        'id': release['id'],
        'url': release['html_url'],
        'tag': release['tag_name'],
        'draft': release['draft'],
        'prerelease': release['prerelease'],
        'verified_assets': len(actual),
        'source_commit': commit,
    }
    (evidence / 'github-release-status.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(json.dumps(summary, ensure_ascii=False), flush=True)
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True, help='릴리스 버전 (예: 0.9.19)')
    parser.add_argument('--mode', required=True, choices=['create', 'upload', 'verify', 'publish'], help='릴리스 작업 단계')
    parser.add_argument('--title', help='create 시 사용할 릴리스 제목')
    parser.add_argument('--repo', default=DEFAULT_REPO, help='GitHub 저장소 (owner/name)')
    parser.add_argument('--root', type=Path, default=REPO_ROOT, help='저장소 루트 경로')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    run_release(args.version, args.mode, title=args.title, repo=args.repo, root=args.root)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

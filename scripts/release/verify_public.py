"""비로그인(익명) 공개 Release 접근·자산 SHA256·태그 커밋·업데이트 조회·이전 Release 불변성 검증."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.request
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT_DIR = SCRIPTS_DIR.parent
for entry in (str(SCRIPTS_DIR), str(REPO_ROOT_DIR)):
    if entry not in sys.path:
        sys.path.insert(0, entry)

from bmk_studio.updates import available_release  # noqa: E402
from release.common import (  # noqa: E402
    DEFAULT_REPO,
    REPO_ROOT,
    normalize_repo,
    normalize_version,
    read_commit,
    release_paths,
)


def _fetch(url: str, method: str = 'GET'):
    request = urllib.request.Request(url, method=method, headers={'User-Agent': 'BMK-public-release-check'})
    return urllib.request.urlopen(request, timeout=60)


def verify_public_release(
    version: str,
    previous_version: str,
    *,
    repo: str = DEFAULT_REPO,
    commit: str | None = None,
    root: Path = REPO_ROOT,
    fetcher=_fetch,
) -> dict:
    """인증 헤더 없이 공개 Release·태그·원시 소스·업데이트 응답·이전 릴리스 불변성을 검증합니다."""
    info = release_paths(version, root)
    ver = info['version']
    prev_ver = normalize_version(previous_version)
    tag_name = info['tag']
    repo = normalize_repo(repo)
    evidence = info['evidence_dir']
    expected_commit = read_commit(evidence, commit)
    api_base = f'https://api.github.com/repos/{repo}'

    def get_json(path: str):
        with fetcher(api_base + path) as response:
            return json.load(response)

    release = get_json(f'/releases/tags/{tag_name}')
    if release.get('draft') is not False or release.get('prerelease') is not True:
        raise RuntimeError(f'공개 prerelease 상태가 아닙니다: draft={release.get("draft")}, prerelease={release.get("prerelease")}')

    expected = json.loads((evidence / 'asset-index.json').read_text(encoding='utf-8'))
    assets = {a['name']: a for a in release['assets']}
    if set(assets) != {a['name'] for a in expected}:
        raise RuntimeError('공개 Release 자산 목록이 asset-index.json과 다릅니다.')

    access = []
    for item in expected:
        asset = assets[item['name']]
        if (
            asset.get('state') != 'uploaded'
            or asset.get('size') != item['size']
            or asset.get('digest') != 'sha256:' + item['sha256']
        ):
            raise RuntimeError(f'공개 자산 메타 검증 실패: {item["name"]}')
        if item['size'] < 8 * 1024**2:
            with fetcher(asset['browser_download_url']) as response:
                body = response.read(8 * 1024**2)
                if len(body) != item['size'] or hashlib.sha256(body).hexdigest() != item['sha256']:
                    raise RuntimeError(f'소용량 공개 자산 SHA256 불일치: {item["name"]}')
            access.append({'name': item['name'], 'anonymous_download_sha256_verified': True})
        else:
            with fetcher(asset['browser_download_url'], 'HEAD') as response:
                if response.status != 200:
                    raise RuntimeError(f'대용량 공개 자산 HEAD 실패({response.status}): {item["name"]}')
                size = response.headers.get('Content-Length')
                if size is not None and int(size) != item['size']:
                    raise RuntimeError(f'대용량 공개 자산 Content-Length 불일치: {item["name"]}')
            access.append({'name': item['name'], 'anonymous_download_head_status': 200, 'github_sha256_verified': True})

    tag = get_json(f'/git/ref/tags/{tag_name}')['object']
    if tag.get('type') == 'tag':
        tag = get_json(f'/git/tags/{tag["sha"]}')['object']
    if tag.get('type') != 'commit' or tag.get('sha') != expected_commit:
        raise RuntimeError(f'태그 커밋 불일치: 기대 {expected_commit}, 실제 {tag}')

    with fetcher(f'https://raw.githubusercontent.com/{repo}/{tag_name}/bmk_studio/__init__.py') as response:
        if ver.encode('utf-8') not in response.read():
            raise RuntimeError(f'공개 원시 소스에서 버전 {ver}을 찾지 못했습니다.')

    with fetcher(api_base + '/releases?per_page=100') as response:
        payload = response.read()
    update = available_release(payload, prev_ver)
    if not update or update.get('version') != ver or update.get('url') != release['html_url']:
        raise RuntimeError(f'공개 업데이트 응답 불일치: {update}')
    if available_release(payload, ver) is not None:
        raise RuntimeError('현재 버전에 대해 불필요한 업데이트 알림이 반환되었습니다.')

    def project(a: dict) -> dict:
        return {key: a.get(key) for key in ('id', 'name', 'size', 'digest')}

    for old in json.loads((evidence / 'previous-releases.json').read_text(encoding='utf-8')):
        current = get_json(f'/releases/{old["id"]}')
        if sorted(map(project, current['assets']), key=lambda a: a['name']) != sorted(old['assets'], key=lambda a: a['name']):
            raise RuntimeError(f'기존 Release 자산 변경 감지: {old.get("tag_name")}')

    prs = [{'number': pr['number'], 'head': pr['head']['ref']} for pr in get_json('/pulls?state=open')]
    summary = {
        'passed': True,
        'version': ver,
        'release_url': release['html_url'],
        'source_commit': tag['sha'],
        'anonymous_assets': access,
        'update': update,
        'previous_release_assets_unchanged': True,
        'dependabot_prs': prs,
    }
    (evidence / 'anonymous-publication.json').write_text(json.dumps(summary, indent=2), encoding='utf-8')
    print(json.dumps(summary, indent=2))
    return summary


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--version', required=True, help='검증 대상 릴리스 버전 (예: 0.9.19)')
    parser.add_argument('--previous-version', required=True, help='업데이트 감지 비교용 이전 버전 (예: 0.9.18)')
    parser.add_argument('--repo', default=DEFAULT_REPO, help='GitHub 저장소 (owner/name)')
    parser.add_argument('--commit', help='대상 40자 커밋 SHA (생략 시 validation-<버전>/commit.txt)')
    parser.add_argument('--root', type=Path, default=REPO_ROOT, help='저장소 루트 경로')
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    verify_public_release(args.version, args.previous_version, repo=args.repo, commit=args.commit, root=args.root)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

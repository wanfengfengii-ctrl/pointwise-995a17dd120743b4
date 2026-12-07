import json
from tempfile import TemporaryDirectory

from tests.fixtures import emit_scenario, load_samples
from tests.http_driver import RunningDesk


def request(desk, method, path, payload=None, status_code=200):
    code, result = desk.call(method, path, payload)
    if code != status_code:
        raise RuntimeError(f'{method} {path} 返回 HTTP {code}，业务响应为 {result!r}')
    return result


def main():
    samples = load_samples()
    with TemporaryDirectory(prefix='microscope-demo-') as root, RunningDesk(root) as desk:
        request(desk, 'POST', '/lessons', {'lesson': 'L1', 'mounts': {'甲': 'north', '乙': 'south'}})
        original = request(desk, 'POST', '/shots', {'lesson': 'L1', 'trigger': 'T17', 'samples': samples['T17']})
        proof = request(desk, 'GET', '/proof?lesson=L1&trigger=T17')
        first = proof['frames'][0]
        counts = [first['counts'][0], first['counts'][255], sum(first['counts']), first['minimum'], first['maximum']]
        issued = request(desk, 'POST', '/comparisons', {'lesson': 'L1', 'trigger': 'T17', 'request_id': 'R17'})
        path = '/comparisons/' + issued['comparison_id']
        before = request(desk, 'GET', path)
        for trigger in ('T18', 'T19'):
            next_shot = request(desk, 'POST', '/shots', {'lesson': 'L1', 'trigger': trigger, 'samples': samples[trigger]})
            if next_shot['status'] != 'ready':
                raise RuntimeError('后续观测未齐备')
        after = request(desk, 'GET', path)
        pixels = [frame['gray'] for frame in after['images']]
        expected_pixels = [[0, 255, 255], [12, 12, 160]]
        observed_refs = [{key: value for key, value in frame.items() if key != 'gray'} for frame in after['images']]
        if (counts != [1, 2, 3, 0, 255] or pixels != expected_pixels or before != after
                or observed_refs != original['frames'] or [frame['mount'] for frame in observed_refs] != ['甲', '乙']):
            raise RuntimeError('校样或周转后的原对照与实拍不一致')
        emit_scenario('v1', samples['T17'], [1, 2, 3, 0, 255], counts, expected_pixels, pixels,
                      ['capture/ring.py', 'proof/histogram.py', 'proof/pair.py', 'view/read.py'],
                      '手数甲图灰度及总量，逐项比较观众读回的原始像素')
        blocked = request(desk, 'POST', '/lessons/L1/handover', {}, status_code=409)
        request(desk, 'POST', path + '/close', {})
        ended = request(desk, 'GET', path)
        summary = request(desk, 'POST', '/lessons/L1/handover', {})
        request(desk, 'POST', '/lessons', {'lesson': 'L2', 'mounts': {'甲': 'north', '乙': 'south'}})
        fresh = request(desk, 'POST', '/shots', {'lesson': 'L2', 'trigger': 'T17', 'samples': samples['T17']})
        if (blocked['status'] != 'unsettled' or ended['status'] != 'ended' or 'images' in ended
                or summary['status'] != 'handed_over'
                or [shot['trigger'] for shot in summary['observations']] != ['T17', 'T18', 'T19']
                or summary['comparisons'] != [issued | {'status': 'ended'}]
                or {frame['frame_id'] for frame in fresh['frames']} & {frame['frame_id'] for frame in original['frames']}):
            raise RuntimeError('结束、交班或新课的结果不正确')
        print(json.dumps({'proof_range': counts[-2:], 'issued': issued, 'replayed_images': after['images'],
                          'handover': summary, 'new_observation': fresh}, ensure_ascii=False))


if __name__ == '__main__':
    main()

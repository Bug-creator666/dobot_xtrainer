"""Resolve converted dataset start poses without opening hardware or loading a policy."""
import json
import math
from pathlib import Path

from core import RequestError


def _dataset_pose(dataset):
    if not isinstance(dataset, str) or not dataset:
        return None
    root = Path(dataset).expanduser()
    if not root.is_absolute():
        return None
    try:
        path = (root / 'doc/state_center.json').resolve()
        if not path.is_file():
            return None
        data = json.loads(path.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            raise ValueError('JSON 必须为对象')
        state = data.get('state')
        if not isinstance(state, list) or len(state) != 14 or not all(math.isfinite(float(x)) for x in state):
            raise ValueError('需要有限的 14 维 state')
        if any(not 0 <= float(state[i]) <= 1 for i in (6, 13)):
            raise ValueError('夹爪目标必须在 [0, 1]')
    except OSError:
        return None
    except (ValueError, TypeError) as exc:
        raise RequestError(f'数据集起始位姿文件无效：{path}：{exc}') from exc
    return {'path': str(path), 'dataset_root': str(path.parent.parent)}


def resolve_start_pose(checkpoint, dataset=None, configured=None):
    trained_dataset = None
    if checkpoint:
        try:
            cfg = json.loads((Path(checkpoint).expanduser() / 'train_config.json').read_text(encoding='utf-8'))
            trained_dataset = cfg.get('dataset', {}).get('root')
        except (OSError, ValueError, TypeError, AttributeError):
            pass
    for root, source in ((trained_dataset, 'checkpoint'), (dataset, 'conversion')):
        candidate = _dataset_pose(root)
        if candidate:
            return {**candidate, 'source': source}
    if configured:
        path = Path(configured).expanduser()
        if path.name == 'state_center.json' and path.parent.name == 'doc':
            candidate = _dataset_pose(str(path.parent.parent))
            if candidate:
                return {**candidate, 'source': 'configured'}
    raise RequestError('未找到数据集的 doc/state_center.json，请先完成数据转换，或取消自动关联后手动指定')

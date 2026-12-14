"""Read-only directory listings for local and SSH path controls."""
from pathlib import Path
import os


def browse_paths(value='', *, kind='directory', suffix='', hidden=False, search='', offset=0):
    if kind not in {'directory', 'file'}:
        raise ValueError('无效的路径类型')
    if suffix not in {'', '.json'}:
        raise ValueError('无效的文件类型')
    if offset < 0:
        raise ValueError('无效的分页位置')
    # Keep symlink spellings: resolving a conda bin/python link would lose its environment.
    requested = Path(os.path.abspath(os.path.expanduser(value or str(Path.home()))))
    if value and not Path(os.path.expanduser(value)).is_absolute():
        raise ValueError('请选择绝对路径')
    exists = requested.exists()
    directory = requested
    while not directory.is_dir():
        parent = directory.parent
        if parent == directory:
            raise ValueError('找不到可读取的父目录')
        directory = parent
    items = []
    try:
        with os.scandir(directory) as children:
            for child in children:
                if not hidden and child.name.startswith('.'):
                    continue
                if search.casefold() not in child.name.casefold():
                    continue
                try:
                    is_dir = child.is_dir()
                    if not is_dir and (kind == 'directory' or not child.is_file()):
                        continue
                except OSError:
                    continue
                if not is_dir and suffix and not child.name.lower().endswith(suffix):
                    continue
                items.append({'name': child.name, 'path': str(directory / child.name),
                              'kind': 'directory' if is_dir else 'file'})
    except PermissionError:
        raise ValueError('没有权限读取此目录，请选择其他位置') from None
    items.sort(key=lambda item: (item['kind'] != 'directory', item['name'].casefold(), item['name']))
    end = min(offset + 200, len(items))
    return {'path': str(directory), 'parent': str(directory.parent),
            'requested': str(requested), 'requested_exists': exists,
            'entries': items[offset:end], 'total': len(items),
            'next_offset': end if end < len(items) else None}

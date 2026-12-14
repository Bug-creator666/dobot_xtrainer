"""Workspace boundaries for Xtrainer collection, expressed in millimetres."""
import configparser
import math


WORKSPACE_SECTION = 'WORKSPACE'
WORKSPACE_DEFAULTS = {
    'left_x_min': -450, 'left_x_max': 290, 'left_z_min': 44,
    'right_x_min': -290, 'right_x_max': 450, 'right_z_min': 42,
    'y_min': -750, 'y_max': -160,
}


def validate_workspace(values):
    if set(values) != WORKSPACE_DEFAULTS.keys():
        raise ValueError('工作台空间范围字段不完整或存在未知字段')
    numbers = {}
    for name, value in values.items():
        try:
            if isinstance(value, bool):
                raise ValueError
            number = float(value)
            if not math.isfinite(number):
                raise ValueError
        except (TypeError, ValueError, OverflowError) as error:
            raise ValueError('工作台空间范围必须填写有效的毫米数值') from error
        numbers[name] = number
    for axis, label in [('left_x','左臂 X'), ('right_x','右臂 X'), ('y','共用 Y')]:
        if numbers[axis+'_min'] >= numbers[axis+'_max']:
            raise ValueError(label+' 的最小值必须小于最大值')
    return numbers


def read_workspace(config):
    values = {name: config.get(WORKSPACE_SECTION, name, fallback=default)
              for name, default in WORKSPACE_DEFAULTS.items()}
    return validate_workspace(values)


def load_workspace(path):
    config = configparser.ConfigParser(interpolation=None)
    with path.open(encoding='utf-8') as source:
        config.read_file(source)
    return read_workspace(config)


def inside_workspace(position_mm, arm, limits):
    x, y, z = position_mm
    return (limits[arm+'_x_min'] <= x <= limits[arm+'_x_max']
            and limits['y_min'] <= y <= limits['y_max']
            and z > limits[arm+'_z_min'])

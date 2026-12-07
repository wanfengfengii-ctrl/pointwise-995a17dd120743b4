from dataclasses import dataclass

MOUNT_ORDER = ('甲', '乙')


@dataclass(frozen=True)
class MountBinding:
    first: str
    second: str

    def items(self):
        return zip(MOUNT_ORDER, (self.first, self.second), strict=True)

    def as_dict(self):
        return dict(self.items())


def validate_mounts(value, stations):
    if not isinstance(value, dict) or set(value) != set(MOUNT_ORDER):
        raise ValueError('两镜位均须绑定')
    first, second = (value[mount] for mount in MOUNT_ORDER)
    if any(not isinstance(station, str) or station not in stations for station in (first, second)):
        raise ValueError('存在未知实镜站')
    if first == second:
        raise ValueError('两镜位须对应不同站点')
    return MountBinding(first, second)


def check_mount_conflict(binding, active_bindings):
    stations = {binding.first, binding.second}
    return any(stations.intersection((active.first, active.second)) for active in active_bindings)

"""推論結果から「送る状態」を決める（サーバー側 ADR-0007 / F-10〜F-12）。

毎フレームの推論はちらつくので、そのまま送らない。

- 階: 同じ値が FLOOR_CONFIRM_FRAMES フレーム続いたら確定する。読めない（0）フレームは数えない。
- 方向: 矢印が無いフレームは停止（F-12）。同じ値が DIRECTION_CONFIRM_FRAMES フレーム続いたら確定する。
- 人数: 階か方向が確定して変わったときは、その時点の人数を一緒に載せる。
  停止中に人数だけが変わったときは、OCCUPANCY_HOLD_SECONDS 秒続いたら確定する。
  移動中に人数だけが変わっても送らない（次の階の確定で載る）。

推論も MQTT も使わないので、時刻を渡してテストできる。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

STOP, UP, DOWN = 0, 1, 2


@dataclass(frozen=True)
class ElevatorState:
    floor: int
    occupancy: int
    direction: int


class _Confirm:
    """同じ値が n 回続いたら確定する。"""

    def __init__(self, frames: int):
        self.frames = max(1, int(frames))
        self.candidate: Optional[int] = None
        self.count = 0
        self.value: Optional[int] = None

    def update(self, raw: int) -> Optional[int]:
        if raw == self.candidate:
            self.count += 1
        else:
            self.candidate = raw
            self.count = 1
        if self.count >= self.frames:
            self.value = raw
        return self.value


class StateFilter:
    def __init__(
        self,
        floor_confirm_frames: int = 3,
        direction_confirm_frames: int = 3,
        occupancy_hold_seconds: float = 3.0,
    ):
        self._floor = _Confirm(floor_confirm_frames)
        self._direction = _Confirm(direction_confirm_frames)
        self.occupancy_hold_seconds = float(occupancy_hold_seconds)
        self._occ_candidate: Optional[int] = None
        self._occ_since = 0.0
        self.state: Optional[ElevatorState] = None

    def update(self, raw_floor: int, raw_direction: int, occupancy: int, now: float) -> Optional[ElevatorState]:
        """1 フレーム分を入れ、今の「送る状態」を返す。階がまだ確定していなければ None。"""
        if raw_floor:
            self._floor.update(int(raw_floor))
        direction = self._direction.update(int(raw_direction)) or STOP
        floor = self._floor.value
        occupancy = int(occupancy)

        if occupancy != self._occ_candidate:
            self._occ_candidate = occupancy
            self._occ_since = now

        if floor is None:
            return None

        previous = self.state
        if previous is None or floor != previous.floor or direction != previous.direction:
            # 階か方向が変わった（または初回）。人数はその時点の値を載せる。
            self.state = ElevatorState(floor, occupancy, direction)
        elif (
            direction == STOP
            and occupancy != previous.occupancy
            and now - self._occ_since >= self.occupancy_hold_seconds
        ):
            self.state = ElevatorState(floor, occupancy, direction)
        return self.state

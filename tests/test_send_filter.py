from send_filter import DOWN, STOP, UP, ElevatorState, StateFilter


def feed(f, frames, floor, direction, occ, start, step=0.1):
    state = None
    t = start
    for _ in range(frames):
        state = f.update(floor, direction, occ, t)
        t += step
    return state, t


def test_floor_needs_consecutive_frames():
    f = StateFilter(floor_confirm_frames=3, direction_confirm_frames=1)
    assert f.update(5, STOP, 0, 0.0) is None
    assert f.update(5, STOP, 0, 0.1) is None
    assert f.update(5, STOP, 0, 0.2) == ElevatorState(5, 0, STOP)


def test_single_frame_misread_does_not_change_floor():
    f = StateFilter(floor_confirm_frames=3, direction_confirm_frames=1)
    feed(f, 3, 5, STOP, 0, 0.0)
    assert f.update(8, STOP, 0, 1.0).floor == 5
    assert f.update(5, STOP, 0, 1.1).floor == 5


def test_unreadable_floor_keeps_last_confirmed():
    f = StateFilter(floor_confirm_frames=2, direction_confirm_frames=1)
    feed(f, 2, 5, STOP, 0, 0.0)
    assert f.update(0, STOP, 0, 1.0).floor == 5


def test_missing_arrow_means_stop_after_confirmation():
    f = StateFilter(floor_confirm_frames=1, direction_confirm_frames=3)
    state, t = feed(f, 3, 5, UP, 0, 0.0)
    assert state.direction == UP
    # 矢印が 1 フレームだけ消えても停止にしない
    assert f.update(5, STOP, 0, t).direction == UP
    state, _ = feed(f, 3, 5, STOP, 0, t + 0.1)
    assert state.direction == STOP


def test_occupancy_change_while_stopped_waits_hold_seconds():
    f = StateFilter(floor_confirm_frames=1, direction_confirm_frames=1, occupancy_hold_seconds=3)
    f.update(5, STOP, 0, 0.0)
    assert f.update(5, STOP, 2, 10.0).occupancy == 0
    assert f.update(5, STOP, 2, 12.9).occupancy == 0
    assert f.update(5, STOP, 2, 13.0).occupancy == 2


def test_occupancy_flicker_while_stopped_is_not_reported():
    f = StateFilter(floor_confirm_frames=1, direction_confirm_frames=1, occupancy_hold_seconds=3)
    f.update(5, STOP, 0, 0.0)
    f.update(5, STOP, 1, 10.0)
    f.update(5, STOP, 0, 11.0)
    assert f.update(5, STOP, 1, 12.0).occupancy == 0
    assert f.update(5, STOP, 1, 14.9).occupancy == 0
    assert f.update(5, STOP, 1, 15.0).occupancy == 1


def test_occupancy_change_while_moving_rides_on_next_floor():
    f = StateFilter(floor_confirm_frames=1, direction_confirm_frames=1, occupancy_hold_seconds=3)
    f.update(5, UP, 1, 0.0)
    assert f.update(5, UP, 3, 10.0).occupancy == 1
    assert f.update(6, UP, 3, 11.0) == ElevatorState(6, 3, UP)


def test_direction_change_carries_current_occupancy():
    f = StateFilter(floor_confirm_frames=1, direction_confirm_frames=1, occupancy_hold_seconds=3)
    f.update(5, STOP, 1, 0.0)
    assert f.update(5, DOWN, 2, 0.1) == ElevatorState(5, 2, DOWN)

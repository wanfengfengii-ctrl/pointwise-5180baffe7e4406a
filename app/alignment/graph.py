from collections import deque

from app.alignment.models import AlignmentError


def build_adjacency(measurements):
    adjacency = {}
    for measurement in measurements:
        adjacency.setdefault(measurement.left_specimen_id, []).append(
            (measurement.measurement_id, measurement.right_specimen_id, measurement.delta),
        )
        adjacency.setdefault(measurement.right_specimen_id, []).append(
            (measurement.measurement_id, measurement.left_specimen_id, -measurement.delta),
        )
    for edges in adjacency.values():
        edges.sort(key=lambda edge: (edge[0], edge[1]))
    return adjacency


def assign_potentials(measurements):
    """Return specimen -> grid value, requiring all active relations to hold.

    A closed loop with zero accumulated delta is accepted; a loop with a
    non-zero sum is a contradiction.
    """
    adjacency = build_adjacency(measurements)
    values = {}
    for start in adjacency:
        if start in values:
            continue
        values[start] = 0
        queue = deque([start])
        while queue:
            current = queue.popleft()
            for measurement_id, other, signed_delta in adjacency[current]:
                expected = values[current] + signed_delta
                if other in values:
                    if values[other] != expected:
                        raise AlignmentError(
                            'evidence_conflict',
                            f'现用实测 {measurement_id} 与已有格差矛盾',
                            409,
                        )
                else:
                    values[other] = expected
                    queue.append(other)
    return values, adjacency


def find_path(adjacency, start, goal):
    """Shortest chain of active measurement ids from start to goal."""
    visited = {start}
    queue = deque([(start, ())])
    while queue:
        current, path = queue.popleft()
        if current == goal:
            return list(path)
        for measurement_id, other, _ in adjacency[current]:
            if other not in visited:
                visited.add(other)
                queue.append((other, path + (measurement_id,)))
    return None


def chain_delta(measurements_by_id, start, goal, basis):
    """Check that the listed measurements form a simple chain start -> goal."""
    current = start
    visited = {start}
    total = 0
    for measurement_id in basis:
        measurement = measurements_by_id.get(measurement_id)
        if measurement is None:
            return None
        if current == measurement.left_specimen_id:
            current = measurement.right_specimen_id
            total += measurement.delta
        elif current == measurement.right_specimen_id:
            current = measurement.left_specimen_id
            total -= measurement.delta
        else:
            return None
        if current in visited:
            return None
        visited.add(current)
    return total if current == goal else None


def specimen_sets(measurements):
    return {measurement.left_specimen_id for measurement in measurements} | {
        measurement.right_specimen_id for measurement in measurements
    }

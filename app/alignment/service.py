from contextlib import closing

from app.alignment.graph import assign_potentials, build_adjacency, find_path
from app.alignment.models import AlignmentError, AlignmentSheet, Measurement, decode_token, encode_token
from app.alignment.repository import AlignmentRepository
from app.comparison.models import ComparisonMode
from app.runtime.database import open_database, read_transaction, write_transaction


class AlignmentService:
    """Active measurement evidence for one frozen alignment revision.

    The public commitment is ``fixed``: once a practice sheet is issued, every
    measurement recorded as its original basis must stay active.  Adjustments
    that do not touch that basis remain available.  The measurements of a
    sheet are the actual chain shown at preview time, not merely the two
    endpoints, so an equivalent replacement issued behind the same endpoints
    still invalidates an old preview.
    """

    POLICY = 'fixed'

    def __init__(self, database, catalog, repository, settlement_repository, clock):
        self.database = database
        self.catalog = catalog
        self.repository = repository
        self.settlement_repository = settlement_repository
        self.clock = clock

    # -- frozen catalogue -------------------------------------------------
    def _revision(self, db, revision_id):
        revision = self.catalog.read_published_revision(revision_id, db=db)
        return revision, {item.id for item in revision.specimens}

    def _member(self, members, specimen_id):
        if not isinstance(specimen_id, str) or specimen_id not in members:
            raise AlignmentError('unknown_specimen', '标本须为该冻结目录的成员', 404)
        return specimen_id

    # -- measurements -----------------------------------------------------
    def _measurement_of(self, completion):
        delta = completion.directed_delta()
        if delta is None:
            raise AlignmentError('invalid_measurement', '实测须有完整的两屏读数', 409)
        screens = {fact.screen_id: fact for fact in completion.screens}
        left, right = screens['left'], screens['right']
        if left.specimen_id == right.specimen_id:
            raise AlignmentError('invalid_measurement', '实测的两屏须为两件不同标本', 409)
        if left.reading is None or right.reading is None:
            raise AlignmentError('invalid_measurement', '实测须有完整的两屏读数', 409)
        return Measurement(completion.comparison_id, completion.revision_id,
                           left.specimen_id, right.specimen_id, delta)

    def _review(self, db, revision_id, measurement_id):
        completion = self.settlement_repository.find_completion(db, measurement_id)
        if completion is None:
            if self.repository.comparison_status(db, measurement_id) is not None:
                raise AlignmentError('invalid_measurement', f'实测 {measurement_id} 尚未完成', 409)
            raise AlignmentError('unknown_measurement', f'没有实测 {measurement_id}', 404)
        if completion.revision_id != revision_id or completion.mode != ComparisonMode.ALIGNMENT:
            raise AlignmentError('foreign_measurement', f'实测 {measurement_id} 不属于该冻结目录', 409)
        return self._measurement_of(completion)

    def _collect(self, db, revision_id):
        active_ids = [row.measurement_id for row in self.repository.list_evidence(db, revision_id)]
        measurements = [self._review(db, revision_id, item) for item in active_ids]
        assign_potentials(measurements)
        return measurements, active_ids

    # -- state -----------------------------------------------------------
    def read_state(self, revision_id):
        with closing(open_database(self.database)) as db, read_transaction(db):
            self._revision(db, revision_id)
            _, active_ids = self._collect(db, revision_id)
            sheet = self.repository.get_sheet(db, revision_id)
            return {
                'revision_id': revision_id,
                'policy': self.POLICY,
                'active_measurement_ids': active_ids,
                'sheet_id': sheet.sheet_id if sheet is not None else None,
            }

    def _preview_payload(self, revision_id, members, from_id, to_id, measurements):
        self._member(members, from_id)
        self._member(members, to_id)
        if from_id == to_id:
            raise AlignmentError('invalid_endpoint', '起点与终点须为两件不同标本', 422)
        basis = find_path(build_adjacency(measurements), from_id, to_id)
        if basis is None:
            raise AlignmentError('not_connected', '两端在该版现用依据下不相通', 409, {'current': None})
        by_id = {measurement.measurement_id: measurement for measurement in measurements}
        delta = chain_total(by_id, from_id, basis)
        if delta is None:
            raise AlignmentError('not_connected', '两端在该版现用依据下不相通', 409, {'current': None})
        return {
            'from_specimen_id': from_id,
            'to_specimen_id': to_id,
            'delta': delta,
            'basis': basis,
            'basis_token': encode_token(revision_id, from_id, to_id, delta, basis),
        }

    def preview(self, revision_id, from_id, to_id):
        if not isinstance(from_id, str) or not isinstance(to_id, str):
            raise AlignmentError('invalid_endpoint', '请提供两端标本号', 422)
        with closing(open_database(self.database)) as db, read_transaction(db):
            _, members = self._revision(db, revision_id)
            measurements, _ = self._collect(db, revision_id)
            return self._preview_payload(revision_id, members, from_id, to_id, measurements)

    def available_measurements(self, revision_id):
        with closing(open_database(self.database)) as db, read_transaction(db):
            self._revision(db, revision_id)
            choices = []
            for comparison_id in self.repository.alignment_measurement_ids(db, revision_id):
                try:
                    choices.append(self._review(db, revision_id, comparison_id))
                except AlignmentError:
                    continue
            return choices

    # -- adjustments ------------------------------------------------------
    def adjust(self, revision_id, payload):
        activate = payload.get('activate')
        disable = payload.get('disable')
        for name, value in (('activate', activate), ('disable', disable)):
            if value is not None and (type(value) is not int or not 0 < value <= 2**63 - 1):
                raise AlignmentError('invalid_measurement', f'{name} 须为实测号', 422)
        if activate is None and disable is None:
            raise AlignmentError('empty_adjustment', '请指定启用或停用的实测', 422)
        if activate is not None and activate == disable:
            raise AlignmentError('evidence_conflict', '同一笔不能既启用又停用同一实测', 409)

        with closing(open_database(self.database)) as db, write_transaction(db):
            self._revision(db, revision_id)
            _, current_ids = self._collect(db, revision_id)
            if disable is not None and disable not in current_ids:
                raise AlignmentError('evidence_unavailable', f'实测 {disable} 当前不在用', 409)
            if activate is not None and activate in current_ids:
                raise AlignmentError('evidence_in_use', f'实测 {activate} 当前已在用', 409)

            proposed_ids = [item for item in current_ids if item != disable]
            if activate is not None:
                proposed_ids.append(activate)
            proposed = [self._review(db, revision_id, item) for item in proposed_ids]
            assign_potentials(proposed)  # a same-value loop is fine; a different one conflicts
            self._enforce_sheet(db, revision_id, proposed_ids, proposed)

            if disable is not None:
                self.repository.delete_evidence(db, revision_id, disable)
            if activate is not None:
                self.repository.insert_evidence(db, revision_id, activate, self.clock.now())
            sheet = self.repository.get_sheet(db, revision_id)
            return {
                'revision_id': revision_id,
                'policy': self.POLICY,
                'active_measurement_ids': proposed_ids,
                'sheet_id': sheet.sheet_id if sheet is not None else None,
            }

    def _enforce_sheet(self, db, revision_id, proposed_ids, proposed_measurements):
        sheet = self.repository.get_sheet(db, revision_id)
        if sheet is None:
            return
        if sheet.policy == 'fixed':
            missing = [item for item in sheet.original_basis if item not in proposed_ids]
            if missing:
                raise AlignmentError(
                    'sheet_commitment', f'在用单的原据 {missing} 须保持在用', 409,
                    {'sheet_id': sheet.sheet_id, 'original_basis': list(sheet.original_basis),
                     'current_basis': list(proposed_ids)},
                )
            return
        chain = self._chain(proposed_measurements, sheet.from_specimen_id, sheet.to_specimen_id)
        if chain is None or chain['delta'] != sheet.delta:
            raise AlignmentError(
                'sheet_commitment', '在用单的两端及格差须保持', 409,
                {'sheet_id': sheet.sheet_id, 'original_basis': list(sheet.original_basis),
                 'current_basis': chain['basis'] if chain is not None else None},
            )

    def _chain(self, measurements, from_id, to_id):
        basis = find_path(build_adjacency(measurements), from_id, to_id)
        if basis is None:
            return None
        delta = chain_total({item.measurement_id: item for item in measurements}, from_id, basis)
        return {'basis': basis, 'delta': delta} if delta is not None else None

    # -- practice sheets --------------------------------------------------
    def issue_sheet(self, revision_id, payload):
        document = decode_token(payload.get('basis_token'))
        if document['revision_id'] != revision_id:
            raise AlignmentError('invalid_basis_token', '预览凭据不属于该修订', 409)
        from_id = payload.get('from_specimen_id')
        to_id = payload.get('to_specimen_id')
        if from_id != document['from'] or to_id != document['to']:
            raise AlignmentError('invalid_basis_token', '凭据与所提交的两端不同', 409)

        with closing(open_database(self.database)) as db, write_transaction(db):
            _, members = self._revision(db, revision_id)
            self._member(members, from_id)
            self._member(members, to_id)
            if from_id == to_id:
                raise AlignmentError('invalid_endpoint', '起点与终点须为两件不同标本', 422)
            if self.repository.get_sheet(db, revision_id) is not None:
                raise AlignmentError('sheet_exists', '该版已有在用练习单', 409)

            measurements, active_ids = self._collect(db, revision_id)
            by_id = {measurement.measurement_id: measurement for measurement in measurements}
            seen = tuple(document['basis'])
            delta = chain_total(by_id, from_id, seen) if all(item in by_id for item in seen) else None
            if delta is None or delta != document['delta']:
                current = None
                try:
                    current = self._preview_payload(revision_id, members, from_id, to_id, measurements)
                except AlignmentError:
                    pass
                raise AlignmentError('stale_preview', '领单所见依据已不可用', 409, {'current': current})
            sheet = self.repository.insert_sheet(
                db, revision_id, from_id, to_id, delta, self.POLICY, seen, self.clock.now(),
            )
            return self._sheet_payload(db, revision_id, sheet, measurements, active_ids)

    def read_sheet(self, sheet_id):
        with closing(open_database(self.database)) as db, read_transaction(db):
            sheet = self.repository.get_sheet_by_id(db, sheet_id)
            if sheet is None:
                raise AlignmentError('unknown_sheet', '没有该练习单', 404)
            measurements, active_ids = self._collect(db, sheet.revision_id)
            return self._sheet_payload(db, sheet.revision_id, sheet, measurements, active_ids)

    def _sheet_payload(self, db, revision_id, sheet, measurements, active_ids):
        if sheet.policy == 'fixed':
            current_basis = [item for item in sheet.original_basis if item in active_ids]
        else:
            chain = self._chain(measurements, sheet.from_specimen_id, sheet.to_specimen_id)
            current_basis = list(chain['basis']) if chain is not None else []
        return AlignmentSheet(
            sheet.sheet_id, sheet.revision_id, sheet.from_specimen_id, sheet.to_specimen_id,
            sheet.delta, sheet.policy, sheet.original_basis, tuple(current_basis), sheet.created_at,
        ).as_payload()


def chain_total(measurements_by_id, start, basis):
    """Signed sum of a listed chain, or None when the chain is not simple."""
    current = start
    visited = {start}
    total = 0
    for measurement_id in basis:
        measurement = measurements_by_id.get(measurement_id)
        if measurement is None:
            return None
        if current == measurement.left_specimen_id:
            current, step = measurement.right_specimen_id, measurement.delta
        elif current == measurement.right_specimen_id:
            current, step = measurement.left_specimen_id, -measurement.delta
        else:
            return None
        if current in visited:
            return None
        visited.add(current)
        total += step
    return total

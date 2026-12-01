from app.results.models import PublishedResult, Receipt


class ResultRepository:
    def save_published_result(self, db, result):
        db.execute(
            'INSERT INTO published_results(comparison_id, completion_id, receipt_id) VALUES (?, ?, ?)',
            (result.comparison_id, result.completion_id, result.receipt_id),
        )

    def find_published_result(self, db, comparison_id):
        row = db.execute('SELECT * FROM published_results WHERE comparison_id = ?', (comparison_id,)).fetchone()
        if row is None:
            return None
        return PublishedResult(row['comparison_id'], row['completion_id'], row['receipt_id'])

    def save_receipt(self, db, receipt):
        db.execute(
            'INSERT INTO receipts(receipt_id, comparison_id, issued_at) VALUES (?, ?, ?)',
            (receipt.receipt_id, receipt.comparison_id, receipt.issued_at),
        )

    def get_receipt(self, db, receipt_id):
        row = db.execute('SELECT * FROM receipts WHERE receipt_id = ?', (receipt_id,)).fetchone()
        if row is None:
            return None
        return Receipt(row['receipt_id'], row['comparison_id'], row['issued_at'])

    def record_retrieval(self, db, event):
        db.execute(
            'INSERT INTO retrieval_events(receipt_id, request_id, retrieved_at) VALUES (?, ?, ?)',
            (event.receipt_id, event.request_id, event.retrieved_at),
        )

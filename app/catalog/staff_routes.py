from app.catalog.validation import CatalogValidationError


class CatalogRoutes:
    def __init__(self, catalog):
        self.catalog = catalog

    def post_draft(self, payload):
        return self.catalog.create_draft(payload).as_payload()

    def post_publish(self, revision_id, payload):
        if payload:
            raise CatalogValidationError('unexpected_publish_fields', '请仅在路径中指定发布修订')
        return self.catalog.publish_revision(revision_id).as_payload()

    def get_published(self, revision_id):
        return self.catalog.read_published_revision(revision_id).as_payload()
